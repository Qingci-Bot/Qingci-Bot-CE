# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""飞书 / Lark 官方开放平台适配器 — WebSocket 长连接模式（零新增依赖）

基于飞书 / Lark 开放平台公开的「使用长连接接收事件」协议与 OpenAPI v1，
无需公网 IP / Webhook，仅复用项目已有的 ``httpx`` 与 ``websockets``：

- 鉴权：``POST /open-apis/auth/v3/tenant_access_token/internal`` 获取并缓存
  ``tenant_access_token``（提前 120s 刷新）；鉴权错码自动刷新重试一次
- 长连接：``POST /callback/ws/endpoint`` 获取 wss 地址与 ``PingInterval``，
  采用 ``pbbp2`` 二进制 Protobuf 帧收发（内建纯 Python 编解码器，无额外依赖），
  支持多帧分片重组、``gzip`` 解压与 3 秒内 ACK 回包
- 事件归一化（``im.message.receive_v1`` → OneBot 12 兼容事件，``platform="feishu"``）：
  - 忽略应用自身消息；按 ``event_id`` 有界去重
  - 使用 ``blake2b`` 将 ``open_id`` / ``chat_id`` 稳定映射为 63 位正整数
  - 支持 ``text`` / ``post`` / ``image`` / ``audio`` / ``file`` / ``media`` 与 ``parent_id`` 回复段
  - 群聊准确识别 ``@机器人``（``is_at_bot=True``）并归一化为 ``mention`` + ``text`` 段
- 发送：支持回复（``/messages/{id}/reply``）与直发（``/messages?receive_id_type=...``）；
  富媒体先上传 ``/im/v1/images`` 或 ``/im/v1/files`` 获取 key 后发送
- 下载：``get_image`` / ``get_file`` 经 ``/im/v1/messages/{mid}/resources/{key}``
  拉取字节并转为 ``data:<mime>;base64,...`` URI，打通多模态视觉与 STT 语音识别且不泄漏 token
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import json
import logging
import mimetypes
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlparse

import httpx
from qingci_plugin_sdk.segments import Message
from websockets.asyncio.client import connect as ws_connect

from ...errors import AppError
from .base import PlatformAdapter, PlatformNotConfigured, cancel_and_await

logger = logging.getLogger("qingci-bot.platforms.feishu")

API_BASE_FEISHU = "https://open.feishu.cn"
API_BASE_LARK = "https://open.larksuite.com"

# 帧方法类型（pbbp2.Frame.method）
FRAME_METHOD_CONTROL = 0
FRAME_METHOD_DATA = 1

# token 提前刷新余量（秒）
_TOKEN_REFRESH_MARGIN = 120.0
# 飞书鉴权/token 失效错码
_AUTH_ERROR_CODES = frozenset({99991661, 99991663, 99991664, 99991668, 10003, 10014})
_PERMISSION_ERROR_CODES = frozenset({99991672, 99991679, 230002, 230006, 230013})

# 重连退避参数（秒）
_BACKOFF_MIN = 2.0
_BACKOFF_MAX = 60.0
_OFFLINE_AFTER = 5

# 有界缓存容量
_MAX_ID_MAP = 8192
_MAX_SEEN_IDS = 1024
_MAX_FRAG_GROUPS = 256
_FRAG_TTL = 60.0

_UNSUPPORTED_OB_ACTIONS = (
    "set_group_kick",
    "set_group_ban",
    "set_group_whole_ban",
    "set_group_admin",
    "set_group_card",
    "set_group_name",
    "get_group_member_list",
    "get_group_member_info",
    "set_friend_add_request",
    "set_group_add_request",
    "get_friend_list",
    "get_group_list",
)


# ============ 异常定义 ============


class FeishuAPIError(AppError, RuntimeError):
    """飞书 / Lark 开放平台 API 调用失败"""

    code = "feishu_api_error"

    def __init__(self, message: str, *, err_code: int = 0):
        super().__init__(message)
        self.err_code = err_code


class FeishuAuthError(FeishuAPIError):
    """AppID / AppSecret 无效或 tenant_access_token 被拒"""

    code = "feishu_auth_error"


class FeishuPermissionError(FeishuAPIError):
    """缺少接口权限或机器人不在目标会话"""

    code = "feishu_permission_error"


# ============ 纯 Python pbbp2 Protobuf 编解码器 ============


@dataclass
class FeishuHeader:
    key: str = ""
    value: str = ""


@dataclass
class FeishuFrame:
    seq_id: int = 0
    log_id: int = 0
    service: int = 0
    method: int = 0
    headers: list[FeishuHeader] = field(default_factory=list)
    payload_encoding: str = ""
    payload_type: str = ""
    payload: bytes = b""
    log_id_new: str = ""

    def header_dict(self) -> dict[str, str]:
        return {h.key: h.value for h in self.headers}

    def get_header(self, key: str, default: str = "") -> str:
        for h in self.headers:
            if h.key == key:
                return h.value
        return default


def _encode_varint(value: int) -> bytes:
    if value < 0:
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _decode_varint(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    end = len(data)
    while pos < end:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7
        if shift > 64:
            raise ValueError("Protobuf varint 过长")
    raise ValueError("Protobuf varint 截断")


def _encode_tag(field_number: int, wire_type: int) -> bytes:
    return _encode_varint((field_number << 3) | wire_type)


def _encode_bytes_field(field_number: int, raw: bytes) -> bytes:
    return _encode_tag(field_number, 2) + _encode_varint(len(raw)) + raw


def _encode_str_field(field_number: int, text: str) -> bytes:
    return _encode_bytes_field(field_number, text.encode("utf-8"))


def _encode_header(header: FeishuHeader) -> bytes:
    out = bytearray()
    if header.key:
        out.extend(_encode_str_field(1, header.key))
    if header.value:
        out.extend(_encode_str_field(2, header.value))
    return bytes(out)


def _decode_header(data: bytes) -> FeishuHeader:
    header = FeishuHeader()
    pos = 0
    end = len(data)
    while pos < end:
        tag, pos = _decode_varint(data, pos)
        field_num = tag >> 3
        wire_type = tag & 0x7
        if wire_type == 2:
            length, pos = _decode_varint(data, pos)
            val = data[pos : pos + length]
            pos += length
            if field_num == 1:
                header.key = val.decode("utf-8", errors="replace")
            elif field_num == 2:
                header.value = val.decode("utf-8", errors="replace")
        else:
            pos = _skip_field(data, pos, wire_type)
    return header


def _skip_field(data: bytes, pos: int, wire_type: int) -> int:
    if wire_type == 0:
        _, pos = _decode_varint(data, pos)
        return pos
    if wire_type == 1:
        return pos + 8
    if wire_type == 2:
        length, pos = _decode_varint(data, pos)
        return pos + length
    if wire_type == 5:
        return pos + 4
    raise ValueError(f"不支持的 Protobuf wire type: {wire_type}")


def encode_frame(frame: FeishuFrame) -> bytes:
    """将 ``FeishuFrame`` 编码为飞书 ``pbbp2`` 二进制帧"""
    out = bytearray()
    if frame.seq_id:
        out.extend(_encode_tag(1, 0))
        out.extend(_encode_varint(frame.seq_id))
    if frame.log_id:
        out.extend(_encode_tag(2, 0))
        out.extend(_encode_varint(frame.log_id))
    if frame.service:
        out.extend(_encode_tag(3, 0))
        out.extend(_encode_varint(frame.service))
    if frame.method:
        out.extend(_encode_tag(4, 0))
        out.extend(_encode_varint(frame.method))
    for header in frame.headers:
        out.extend(_encode_bytes_field(5, _encode_header(header)))
    if frame.payload_encoding:
        out.extend(_encode_str_field(6, frame.payload_encoding))
    if frame.payload_type:
        out.extend(_encode_str_field(7, frame.payload_type))
    if frame.payload:
        out.extend(_encode_bytes_field(8, frame.payload))
    if frame.log_id_new:
        out.extend(_encode_str_field(9, frame.log_id_new))
    return bytes(out)


def decode_frame(data: bytes) -> FeishuFrame:
    """将飞书 ``pbbp2`` 二进制帧解码为 ``FeishuFrame``（安全跳过未知字段）"""
    frame = FeishuFrame()
    pos = 0
    end = len(data)
    while pos < end:
        tag, pos = _decode_varint(data, pos)
        field_num = tag >> 3
        wire_type = tag & 0x7
        if wire_type == 0:
            val, pos = _decode_varint(data, pos)
            if field_num == 1:
                frame.seq_id = val
            elif field_num == 2:
                frame.log_id = val
            elif field_num == 3:
                frame.service = val if val < (1 << 31) else val - (1 << 32)
            elif field_num == 4:
                frame.method = val if val < (1 << 31) else val - (1 << 32)
        elif wire_type == 2:
            length, pos = _decode_varint(data, pos)
            if pos + length > end:
                raise ValueError("Protobuf length-delimited 字段截断")
            chunk = data[pos : pos + length]
            pos += length
            if field_num == 5:
                frame.headers.append(_decode_header(chunk))
            elif field_num == 6:
                frame.payload_encoding = chunk.decode("utf-8", errors="replace")
            elif field_num == 7:
                frame.payload_type = chunk.decode("utf-8", errors="replace")
            elif field_num == 8:
                frame.payload = chunk
            elif field_num == 9:
                frame.log_id_new = chunk.decode("utf-8", errors="replace")
        else:
            pos = _skip_field(data, pos, wire_type)
    return frame


# ============ 稳定 ID 工具 ============


def _stable_id(prefix: str, raw_id: str) -> int:
    """blake2b 带类型前缀的稳定 63 位正整数哈希（重启后保持不变）"""
    digest = hashlib.blake2b(f"{prefix}:{raw_id}".encode(), digest_size=8).digest()
    val = int.from_bytes(digest, "big") & ((1 << 63) - 1)
    return val or 1


def _guess_mime(data: bytes, fallback: str = "application/octet-stream") -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data.startswith((b"ID3", b"\xff\xfb", b"\xff\xf3")):
        return "audio/mpeg"
    return fallback


# ============ 飞书 / Lark 适配器 ============


class FeishuAdapter(PlatformAdapter):
    """飞书 / Lark 官方开放平台适配器（WebSocket 长连接 + OpenAPI v1）"""

    name = "feishu"
    display_name = "飞书 / Lark"
    supports_request_approval = False
    supports_media_upload = True
    supports_at_trigger = True

    def __init__(
        self,
        app_id: str = "",
        app_secret: str = "",
        domain: str = "feishu",
        api_base: str = "",
        request_timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        super().__init__()
        self.app_id = (app_id or "").strip()
        self.app_secret = (app_secret or "").strip()
        self.domain = (domain or "feishu").strip().lower()
        if api_base and api_base.strip():
            self.api_base = api_base.strip().rstrip("/")
        elif self.domain == "lark":
            self.api_base = API_BASE_LARK
        else:
            self.api_base = API_BASE_FEISHU
        self.request_timeout = max(5.0, float(request_timeout or 30.0))
        self.max_retries = max(0, int(max_retries))

        # HTTP 与 WS 运行态
        self._http: httpx.AsyncClient | None = None
        self._ws: Any = None
        self._task: asyncio.Task[None] | None = None
        self._ping_task: asyncio.Task[None] | None = None
        self._running = False
        self._connected = False
        self._last_heartbeat = 0.0
        self._ping_interval = 120.0
        self._service_id = 0
        self._reconnect_count = 0

        # 鉴权与 Bot 信息
        self._token = ""
        self._token_expire_at = 0.0
        self._token_lock: asyncio.Lock | None = None
        self._bot_open_id = ""
        self._bot_name = ""

        # 稳定 ID 双向映射与去重
        self._user_raw_by_id: OrderedDict[int, str] = OrderedDict()
        self._group_raw_by_id: OrderedDict[int, str] = OrderedDict()
        self._nickname_by_id: OrderedDict[int, str] = OrderedDict()
        self._seen_events: OrderedDict[str, float] = OrderedDict()
        # 分片重组缓存: message_id -> (total, created_ts, {seq: bytes})
        self._fragments: OrderedDict[str, tuple[int, float, dict[int, bytes]]] = OrderedDict()
        self._bg_tasks: set[asyncio.Task[Any]] = set()

    # ============ 状态 ============

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def last_heartbeat(self) -> float:
        return self._last_heartbeat

    def status_info(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "api_base": self.api_base,
            "bot_open_id": self._bot_open_id,
            "bot_name": self._bot_name,
            "reconnect_count": self._reconnect_count,
            "start_error": self._start_error,
        }

    # ============ ID 映射与去重 ============

    @staticmethod
    def _remember(cache: OrderedDict[Any, Any], key: Any, value: Any, limit: int) -> None:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)

    def _map_user_id(self, open_id: str, nickname: str = "") -> int:
        if not open_id:
            return 0
        uid = _stable_id("feishu_user", open_id)
        if uid not in self._user_raw_by_id:
            logger.info(
                "飞书用户首次出现：id=%s（open_id=%s）%s",
                uid,
                open_id,
                f" 昵称={nickname}" if nickname else "",
            )
        self._remember(self._user_raw_by_id, uid, open_id, _MAX_ID_MAP)
        if nickname:
            self._remember(self._nickname_by_id, uid, nickname, _MAX_ID_MAP)
        return uid

    def _map_group_id(self, chat_id: str) -> int:
        if not chat_id:
            return 0
        gid = _stable_id("feishu_chat", chat_id)
        if gid not in self._group_raw_by_id:
            logger.info("飞书群聊首次出现：id=%s（chat_id=%s）", gid, chat_id)
        self._remember(self._group_raw_by_id, gid, chat_id, _MAX_ID_MAP)
        return gid

    def _resolve_target(self, message_type: str, target_id: int | str) -> tuple[str, str]:
        """解析发送目标为 ``(receive_id_type, receive_id)``"""
        raw = str(target_id or "").strip()
        if raw.startswith("oc_"):
            return "chat_id", raw
        if raw.startswith("ou_"):
            return "open_id", raw
        try:
            num = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"飞书发送失败：无效的 target_id={target_id!r}") from exc
        if message_type == "group":
            chat_id = self._group_raw_by_id.get(num, "")
            if not chat_id:
                raise ValueError(
                    f"飞书发送失败：未知的群聊 target_id={num}（请先收到该群消息或直接传 oc_ 开头的 chat_id）"
                )
            return "chat_id", chat_id
        open_id = self._user_raw_by_id.get(num, "")
        if not open_id:
            raise ValueError(
                f"飞书发送失败：未知的用户 target_id={num}（请先收到该用户消息或直接传 ou_ 开头的 open_id）"
            )
        return "open_id", open_id

    def _is_duplicate(self, event_id: str) -> bool:
        if not event_id:
            return False
        if event_id in self._seen_events:
            return True
        self._remember(self._seen_events, event_id, time.time(), _MAX_SEEN_IDS)
        return False

    # ============ HTTP 与鉴权 ============

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=self.request_timeout)
        return self._http

    def _get_token_lock(self) -> asyncio.Lock:
        if self._token_lock is None:
            self._token_lock = asyncio.Lock()
        return self._token_lock

    async def _get_token(self, *, force_refresh: bool = False) -> str:
        if not self.app_id or not self.app_secret:
            raise PlatformNotConfigured("飞书机器人未配置 app_id / app_secret（platforms.feishu）")
        now = time.time()
        if not force_refresh and self._token and now < self._token_expire_at:
            return self._token
        async with self._get_token_lock():
            now = time.time()
            if not force_refresh and self._token and now < self._token_expire_at:
                return self._token
            client = self._get_http()
            resp = await client.post(
                f"{self.api_base}/open-apis/auth/v3/tenant_access_token/internal",
                json={"app_id": self.app_id, "app_secret": self.app_secret},
            )
            data = resp.json() if resp.content else {}
            code = int(data.get("code", -1) or 0)
            if resp.status_code == 401 or code in _AUTH_ERROR_CODES or code != 0:
                msg = str(data.get("msg") or f"HTTP {resp.status_code}")
                if code in _AUTH_ERROR_CODES or resp.status_code == 401:
                    raise FeishuAuthError(f"飞书鉴权失败: {msg} (code={code})", err_code=code)
                raise FeishuAPIError(
                    f"获取飞书 access_token 失败: {msg} (code={code})", err_code=code
                )
            token = str(data.get("tenant_access_token") or "")
            if not token:
                raise FeishuAuthError("飞书鉴权响应缺少 tenant_access_token")
            expire = max(300.0, float(data.get("expire", 7200) or 7200))
            self._token = token
            self._token_expire_at = time.time() + max(60.0, expire - _TOKEN_REFRESH_MARGIN)
            return token

    async def _api(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data_form: dict[str, Any] | None = None,
        raw_response: bool = False,
    ) -> Any:
        url = path if path.startswith(("http://", "https://")) else f"{self.api_base}{path}"
        client = self._get_http()
        last_exc: Exception | None = None
        token_retried = False

        for attempt in range(self.max_retries + 1):
            token = await self._get_token()
            headers = {"Authorization": f"Bearer {token}"}
            try:
                resp = await client.request(
                    method.upper(),
                    url,
                    params=params,
                    json=json_body,
                    files=files,
                    data=data_form,
                    headers=headers,
                )
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise FeishuAPIError(f"飞书请求网络异常: {exc}") from exc

            if raw_response:
                if resp.status_code == 401 and not token_retried:
                    token_retried = True
                    await self._get_token(force_refresh=True)
                    continue
                if resp.status_code >= 400:
                    raise FeishuAPIError(
                        f"飞书资源下载失败: HTTP {resp.status_code}",
                        err_code=resp.status_code,
                    )
                return resp.content, resp.headers.get("content-type", "")

            try:
                body = resp.json() if resp.content else {}
            except ValueError as exc:
                raise FeishuAPIError(f"飞书接口返回非 JSON（HTTP {resp.status_code}）") from exc

            code = int(body.get("code", 0) or 0)
            if (resp.status_code == 401 or code in _AUTH_ERROR_CODES) and not token_retried:
                token_retried = True
                await self._get_token(force_refresh=True)
                continue
            if code != 0 or resp.status_code >= 400:
                msg = str(body.get("msg") or f"HTTP {resp.status_code}")
                if code in _AUTH_ERROR_CODES or resp.status_code == 401:
                    raise FeishuAuthError(f"飞书鉴权错误: {msg} (code={code})", err_code=code)
                if code in _PERMISSION_ERROR_CODES or resp.status_code == 403:
                    raise FeishuPermissionError(f"飞书权限不足: {msg} (code={code})", err_code=code)
                raise FeishuAPIError(f"飞书 API 错误: {msg} (code={code})", err_code=code)
            return body

        raise FeishuAPIError(f"飞书请求失败: {last_exc}")

    async def _fetch_bot_info(self) -> None:
        try:
            body = await self._api("GET", "/open-apis/bot/v3/info")
            bot_info = body.get("bot") if isinstance(body, dict) else None
            if isinstance(bot_info, dict):
                self._bot_open_id = str(bot_info.get("open_id") or "")
                self._bot_name = str(bot_info.get("app_name") or "")
                logger.info(
                    "飞书机器人信息已获取: name=%s open_id=%s",
                    self._bot_name,
                    self._bot_open_id,
                )
        except Exception as exc:
            logger.warning("获取飞书机器人信息失败（继续连接，@判定将回退名称/任意提及）: %s", exc)

    async def _fetch_ws_endpoint(self) -> str:
        client = self._get_http()
        resp = await client.post(
            f"{self.api_base}/callback/ws/endpoint",
            headers={"locale": "zh"},
            json={"AppID": self.app_id, "AppSecret": self.app_secret},
        )
        body = resp.json() if resp.content else {}
        code = int(body.get("code", -1) or 0)
        if code != 0 or resp.status_code >= 400:
            msg = str(body.get("msg") or f"HTTP {resp.status_code}")
            raise FeishuAPIError(f"获取飞书长连接端点失败: {msg} (code={code})", err_code=code)
        data = body.get("data") or {}
        ws_url = str(data.get("URL") or "").strip()
        if not ws_url:
            raise FeishuAPIError("飞书长连接端点响应缺少 data.URL")
        cfg = data.get("ClientConfig") or {}
        if isinstance(cfg, dict) and cfg.get("PingInterval"):
            try:
                self._ping_interval = max(10.0, float(cfg["PingInterval"]))
            except (TypeError, ValueError):
                pass
        qs = parse_qs(urlparse(ws_url).query)
        raw_sid = (qs.get("service_id") or ["0"])[0]
        try:
            self._service_id = int(raw_sid)
        except (TypeError, ValueError):
            self._service_id = 0
        return ws_url

    # ============ 生命周期与长连接 ============

    async def start(self) -> None:
        if self._running:
            return
        if not self.app_id or not self.app_secret:
            msg = "飞书机器人未配置 app_id / app_secret（platforms.feishu）"
            self._start_error = msg
            raise PlatformNotConfigured(msg)
        self._start_error = ""
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="feishu-ws-loop")

    async def stop(self) -> None:
        self._running = False
        await cancel_and_await(self._ping_task)
        self._ping_task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        await cancel_and_await(self._task)
        self._task = None
        for task in list(self._bg_tasks):
            task.cancel()
        self._bg_tasks.clear()
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()
            self._http = None
        if self._connected:
            self._connected = False
            await self.notify_disconnected()

    async def _run_loop(self) -> None:
        backoff = _BACKOFF_MIN
        failures = 0
        while self._running:
            try:
                await self._get_token()
                await self._fetch_bot_info()
                ws_url = await self._fetch_ws_endpoint()
                async with ws_connect(ws_url, ping_interval=None, max_size=16 * 1024 * 1024) as ws:
                    self._ws = ws
                    was_reconnect = self._reconnect_count > 0
                    self._connected = True
                    self._last_heartbeat = time.time()
                    self._start_error = ""
                    failures = 0
                    backoff = _BACKOFF_MIN
                    self._reconnect_count += 1
                    logger.info("飞书长连接已建立（domain=%s）", self.domain)
                    if was_reconnect:
                        await self.notify_reconnected()
                    else:
                        await self.notify_connected()
                    self._ping_task = asyncio.create_task(
                        self._ping_loop(ws), name="feishu-ws-ping"
                    )
                    try:
                        async for raw in ws:
                            if isinstance(raw, bytes | bytearray):
                                await self._handle_raw_frame(ws, bytes(raw))
                    finally:
                        await cancel_and_await(self._ping_task)
                        self._ping_task = None
                        self._ws = None
            except asyncio.CancelledError:
                raise
            except FeishuAuthError as exc:
                self._start_error = str(exc)
                logger.error("飞书鉴权失败，停止重试: %s", exc)
                self._connected = False
                await self.notify_disconnected()
                break
            except Exception as exc:
                failures += 1
                self._start_error = str(exc)
                logger.warning("飞书长连接异常（第 %d 次）: %s", failures, exc)
                if failures >= _OFFLINE_AFTER and self._connected:
                    self._connected = False
                    await self.notify_disconnected()
            if not self._running:
                break
            await asyncio.sleep(backoff)
            backoff = min(_BACKOFF_MAX, backoff * 2)

    async def _ping_loop(self, ws: Any) -> None:
        while self._running:
            await asyncio.sleep(self._ping_interval)
            ping = FeishuFrame(
                seq_id=0,
                log_id=0,
                service=self._service_id,
                method=FRAME_METHOD_CONTROL,
                headers=[FeishuHeader("type", "ping")],
            )
            try:
                await ws.send(encode_frame(ping))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("发送飞书心跳失败: %s", exc)
                break

    def _reassemble_payload(self, frame: FeishuFrame) -> bytes | None:
        """处理分片重组与 gzip 解压；分片未收齐时返回 ``None``"""
        msg_id = frame.get_header("message_id")
        try:
            total = int(frame.get_header("sum", "1") or "1")
            seq = int(frame.get_header("seq", "0") or "0")
        except (TypeError, ValueError):
            total, seq = 1, 0

        raw_payload = frame.payload
        if total > 1 and msg_id:
            now = time.time()
            # 清理过期分片组
            for key, (_, ts, _) in list(self._fragments.items()):
                if now - ts > _FRAG_TTL:
                    self._fragments.pop(key, None)
            entry = self._fragments.get(msg_id)
            if entry is None:
                parts: dict[int, bytes] = {}
                self._remember(self._fragments, msg_id, (total, now, parts), _MAX_FRAG_GROUPS)
            else:
                _, _, parts = entry
            parts[seq] = raw_payload
            if len(parts) < total:
                return None
            raw_payload = b"".join(parts.get(i, b"") for i in range(total))
            self._fragments.pop(msg_id, None)

        if frame.payload_encoding.lower() == "gzip" and raw_payload:
            raw_payload = gzip.decompress(raw_payload)
        return raw_payload

    async def _handle_raw_frame(self, ws: Any, raw: bytes) -> None:
        try:
            frame = decode_frame(raw)
        except Exception as exc:
            logger.warning("解析飞书 pbbp2 帧失败: %s", exc)
            return

        if frame.method == FRAME_METHOD_CONTROL:
            if frame.get_header("type") == "pong":
                self._last_heartbeat = time.time()
                if frame.payload:
                    try:
                        cfg = json.loads(frame.payload.decode("utf-8"))
                        if isinstance(cfg, dict) and cfg.get("PingInterval"):
                            self._ping_interval = max(10.0, float(cfg["PingInterval"]))
                    except (ValueError, TypeError):
                        pass
            return

        if frame.method != FRAME_METHOD_DATA:
            return

        payload = self._reassemble_payload(frame)
        if payload is None:
            return

        # 立即回发 ACK（飞书要求 3 秒内确认，避免重复投递）
        start_ms = int(time.time() * 1000)
        msg_type = frame.get_header("type")
        ack_headers = list(frame.headers)
        ack_headers.append(FeishuHeader("biz_rt", str(max(0, int(time.time() * 1000) - start_ms))))
        ack_frame = FeishuFrame(
            seq_id=frame.seq_id,
            log_id=frame.log_id,
            service=frame.service,
            method=frame.method,
            headers=ack_headers,
            payload_encoding=frame.payload_encoding,
            payload_type=frame.payload_type,
            payload=json.dumps({"code": 200}).encode("utf-8"),
            log_id_new=frame.log_id_new,
        )
        try:
            await ws.send(encode_frame(ack_frame))
        except Exception as exc:
            logger.debug("发送飞书 ACK 帧失败: %s", exc)

        if msg_type and msg_type != "event":
            return

        task = asyncio.create_task(self._dispatch_event_payload(payload), name="feishu-event")
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _dispatch_event_payload(self, payload: bytes) -> None:
        try:
            body = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning("解析飞书事件 JSON 失败: %s", exc)
            return
        if not isinstance(body, dict):
            return
        event = self.normalize_event(body)
        if event is not None:
            await self.emit_event(event)

    # ============ 入站事件归一化（OneBot 12） ============

    def normalize_event(self, body: dict[str, Any]) -> dict[str, Any] | None:
        """将飞书事件体归一化为 OneBot 12 事件字典（不支持/重复/自身消息返回 ``None``）"""
        header = body.get("header") or {}
        event_type = str(header.get("event_type") or "")
        if event_type != "im.message.receive_v1":
            return None

        event = body.get("event") or {}
        message = event.get("message") or {}
        sender = event.get("sender") or {}
        event_id = str(header.get("event_id") or message.get("message_id") or "")
        if self._is_duplicate(event_id):
            return None

        sender_type = str(sender.get("sender_type") or "")
        sender_id_obj = sender.get("sender_id") or {}
        sender_open_id = str(sender_id_obj.get("open_id") or "")
        if sender_type == "app" or (self._bot_open_id and sender_open_id == self._bot_open_id):
            return None

        message_id = str(message.get("message_id") or event_id)
        chat_id = str(message.get("chat_id") or "")
        chat_type = str(message.get("chat_type") or "p2p")
        is_group = chat_type == "group"

        user_id = self._map_user_id(sender_open_id)
        group_id = self._map_group_id(chat_id) if is_group else 0
        self_id = _stable_id("feishu_bot", self._bot_open_id or self.app_id)

        msg_type = str(message.get("message_type") or "text")
        raw_content = message.get("content") or "{}"
        try:
            content = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
        except json.JSONDecodeError:
            content = {"text": str(raw_content)}
        if not isinstance(content, dict):
            content = {}

        mentions = message.get("mentions") or []
        segments, is_at_bot = self._parse_incoming_segments(
            message_id=message_id,
            msg_type=msg_type,
            content=content,
            mentions=mentions,
            self_id=self_id,
        )
        parent_id = str(message.get("parent_id") or "").strip()
        if parent_id:
            segments.insert(0, {"type": "reply", "data": {"message_id": parent_id}})

        plain_text = "".join(
            str((seg.get("data") or {}).get("text") or "")
            for seg in segments
            if seg.get("type") == "text"
        ).strip()

        create_time_raw = message.get("create_time")
        try:
            ts = int(create_time_raw) / 1000.0 if create_time_raw else time.time()
        except (TypeError, ValueError):
            ts = time.time()

        normalized: dict[str, Any] = {
            "id": event_id,
            "time": ts,
            "type": "message",
            "detail_type": "group" if is_group else "private",
            "sub_type": "",
            "platform": self.name,
            "self_id": self_id,
            "self": {"platform": self.name, "user_id": str(self_id)},
            "message_id": message_id,
            "user_id": user_id,
            "message": segments,
            "alt_message": plain_text,
            "is_at_bot": is_at_bot,
            "_feishu_event": body,
        }
        if is_group:
            normalized["group_id"] = group_id
        return normalized

    def _parse_incoming_segments(
        self,
        *,
        message_id: str,
        msg_type: str,
        content: dict[str, Any],
        mentions: list[dict[str, Any]],
        self_id: int,
    ) -> tuple[list[dict[str, Any]], bool]:
        segments: list[dict[str, Any]] = []
        is_at_bot = False
        mention_by_key: dict[str, dict[str, Any]] = {}
        for m in mentions if isinstance(mentions, list) else ():
            if not isinstance(m, dict):
                continue
            key = str(m.get("key") or "")
            if key:
                mention_by_key[key] = m
            mid_obj = m.get("id") or {}
            m_open_id = str(mid_obj.get("open_id") or "")
            m_name = str(m.get("name") or "")
            if m_open_id and self._bot_open_id and m_open_id == self._bot_open_id:
                is_at_bot = True
            elif not self._bot_open_id and self._bot_name and m_name == self._bot_name:
                is_at_bot = True

        if msg_type == "text":
            text = str(content.get("text") or "")
            if mention_by_key:
                pattern = re.compile("|".join(re.escape(k) for k in mention_by_key))
                cursor = 0
                for match in pattern.finditer(text):
                    if match.start() > cursor:
                        segments.append(
                            {"type": "text", "data": {"text": text[cursor : match.start()]}}
                        )
                    m = mention_by_key[match.group(0)]
                    mid_obj = m.get("id") or {}
                    m_open_id = str(mid_obj.get("open_id") or "")
                    m_name = str(m.get("name") or "")
                    if (self._bot_open_id and m_open_id == self._bot_open_id) or (
                        not self._bot_open_id and self._bot_name and m_name == self._bot_name
                    ):
                        is_at_bot = True
                        segments.append({"type": "mention", "data": {"user_id": str(self_id)}})
                    else:
                        uid = self._map_user_id(m_open_id, m_name) if m_open_id else 0
                        segments.append(
                            {"type": "mention", "data": {"user_id": str(uid or m_open_id)}}
                        )
                    cursor = match.end()
                if cursor < len(text):
                    segments.append({"type": "text", "data": {"text": text[cursor:]}})
            elif text:
                segments.append({"type": "text", "data": {"text": text}})

        elif msg_type == "post":
            post_body = content
            # 兼容按语言包裹（zh_cn / en_us）或直接含 content 字段
            if "content" not in post_body:
                for val in post_body.values():
                    if isinstance(val, dict) and "content" in val:
                        post_body = val
                        break
            title = str(post_body.get("title") or "").strip()
            if title:
                segments.append({"type": "text", "data": {"text": title + "\n"}})
            for para in post_body.get("content") or ():
                if not isinstance(para, list):
                    continue
                for node in para:
                    if not isinstance(node, dict):
                        continue
                    tag = str(node.get("tag") or "")
                    if tag == "text":
                        txt = str(node.get("text") or "")
                        if txt:
                            segments.append({"type": "text", "data": {"text": txt}})
                    elif tag == "a":
                        label = str(node.get("text") or node.get("href") or "")
                        if label:
                            segments.append({"type": "text", "data": {"text": label}})
                    elif tag == "at":
                        at_uid = str(node.get("user_id") or "")
                        at_name = str(node.get("user_name") or "")
                        if (self._bot_open_id and at_uid == self._bot_open_id) or (
                            not self._bot_open_id and self._bot_name and at_name == self._bot_name
                        ):
                            is_at_bot = True
                            segments.append({"type": "mention", "data": {"user_id": str(self_id)}})
                        else:
                            mapped = self._map_user_id(at_uid, at_name) if at_uid else 0
                            segments.append(
                                {"type": "mention", "data": {"user_id": str(mapped or at_uid)}}
                            )
                    elif tag == "img":
                        img_key = str(node.get("image_key") or "")
                        if img_key:
                            segments.append(
                                {
                                    "type": "image",
                                    "data": {"file_id": f"{message_id}:image:{img_key}"},
                                }
                            )
                segments.append({"type": "text", "data": {"text": "\n"}})

        elif msg_type == "image":
            img_key = str(content.get("image_key") or "")
            if img_key:
                segments.append(
                    {"type": "image", "data": {"file_id": f"{message_id}:image:{img_key}"}}
                )

        elif msg_type == "audio":
            file_key = str(content.get("file_key") or "")
            if file_key:
                segments.append(
                    {"type": "voice", "data": {"file_id": f"{message_id}:file:{file_key}"}}
                )

        elif msg_type in ("file", "media"):
            file_key = str(content.get("file_key") or "")
            if file_key:
                seg_kind = "video" if msg_type == "media" else "file"
                data: dict[str, Any] = {"file_id": f"{message_id}:file:{file_key}"}
                if content.get("file_name"):
                    data["name"] = str(content["file_name"])
                segments.append({"type": seg_kind, "data": data})

        return segments, is_at_bot

    # ============ 出站发送与媒体上传 ============

    def _parse_outgoing(self, message: str | list) -> tuple[list[tuple[str, str]], str, str]:
        media: list[tuple[str, str]] = []
        text_parts: list[str] = []
        reply_id = ""
        for seg in Message.from_raw(message).as_dicts():
            seg_type = str(seg.get("type") or "")
            raw_data = seg.get("data")
            data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}
            if seg_type in ("image", "voice", "record", "video", "file"):
                ref = str(data.get("file_id") or data.get("url") or data.get("file") or "")
                if ref:
                    media.append(("voice" if seg_type == "record" else seg_type, ref))
            elif seg_type == "reply":
                reply_id = str(data.get("message_id") or data.get("id") or "").strip()
            elif seg_type == "text":
                text_parts.append(str(data.get("text") or ""))
            elif seg_type == "mention":
                raw_uid = str(data.get("user_id") or "")
                if raw_uid.startswith("ou_"):
                    text_parts.append(f'<at user_id="{raw_uid}"></at> ')
                else:
                    try:
                        uid_num = int(raw_uid)
                    except (TypeError, ValueError):
                        uid_num = 0
                    open_id = self._user_raw_by_id.get(uid_num, "")
                    nick = self._nickname_by_id.get(uid_num, "")
                    if open_id:
                        text_parts.append(f'<at user_id="{open_id}">{nick}</at> ')
            elif seg_type == "mention_all":
                text_parts.append('<at user_id="all">所有人</at> ')
        text = "".join(text_parts).strip()
        return media, text, reply_id

    async def _read_media_bytes(self, ref: str, default_name: str) -> tuple[bytes, str]:
        if ref.startswith("base64://"):
            return base64.b64decode(ref[9:]), default_name
        if ref.startswith("data:"):
            header, _, payload = ref.partition(",")
            raw = base64.b64decode(payload)
            if "image/png" in header:
                default_name = default_name or "image.png"
            elif "audio/ogg" in header:
                default_name = default_name or "audio.ogg"
            elif "audio/mpeg" in header:
                default_name = default_name or "audio.mp3"
            return raw, default_name
        if ref.startswith(("http://", "https://")):
            resp = await self._get_http().get(ref, follow_redirects=True)
            resp.raise_for_status()
            fname = Path(urlparse(ref).path).name or default_name
            return resp.content, fname
        path = Path(ref)
        if not path.is_file():
            raise ValueError(f"飞书富媒体发送失败：文件不存在或无效引用: {ref}")
        return path.read_bytes(), path.name

    async def _upload_image(self, ref: str) -> str:
        raw, fname = await self._read_media_bytes(ref, "image.png")
        mime = _guess_mime(raw, mimetypes.guess_type(fname)[0] or "image/png")
        body = await self._api(
            "POST",
            "/open-apis/im/v1/images",
            data_form={"image_type": "message"},
            files={"image": (fname, raw, mime)},
        )
        image_key = str((body.get("data") or {}).get("image_key") or "")
        if not image_key:
            raise FeishuAPIError("飞书图片上传失败：未返回 image_key")
        return image_key

    async def _upload_file(self, kind: str, ref: str) -> str:
        default_name = "audio.ogg" if kind == "voice" else "file.bin"
        raw, fname = await self._read_media_bytes(ref, default_name)
        ext = Path(fname).suffix.lower().lstrip(".")
        if kind == "voice":
            file_type = "opus"
        elif ext in ("pdf", "doc", "xls", "ppt", "mp4", "opus"):
            file_type = ext
        else:
            file_type = "stream"
        mime = _guess_mime(raw, mimetypes.guess_type(fname)[0] or "application/octet-stream")
        body = await self._api(
            "POST",
            "/open-apis/im/v1/files",
            data_form={"file_type": file_type, "file_name": fname},
            files={"file": (fname, raw, mime)},
        )
        file_key = str((body.get("data") or {}).get("file_key") or "")
        if not file_key:
            raise FeishuAPIError("飞书文件上传失败：未返回 file_key")
        return file_key

    async def _send_raw(
        self,
        *,
        receive_id_type: str,
        receive_id: str,
        msg_type: str,
        content_obj: dict[str, Any],
        reply_id: str = "",
    ) -> dict[str, Any]:
        payload = {
            "msg_type": msg_type,
            "content": json.dumps(content_obj, ensure_ascii=False),
        }
        if reply_id:
            return cast(
                dict[str, Any],
                await self._api(
                    "POST",
                    f"/open-apis/im/v1/messages/{reply_id}/reply",
                    json_body=payload,
                ),
            )
        payload["receive_id"] = receive_id
        return cast(
            dict[str, Any],
            await self._api(
                "POST",
                "/open-apis/im/v1/messages",
                params={"receive_id_type": receive_id_type},
                json_body=payload,
            ),
        )

    async def send_msg(self, message_type: str, target_id: int | str, message: str | list) -> dict:
        detail_type = "group" if message_type == "group" else "private"
        media, text, reply_id = self._parse_outgoing(message)
        if not text and not media:
            raise ValueError("飞书发送失败：消息内容为空")
        receive_id_type, receive_id = self._resolve_target(detail_type, target_id)

        last_res: dict[str, Any] = {}
        if text:
            last_res = await self._send_raw(
                receive_id_type=receive_id_type,
                receive_id=receive_id,
                msg_type="text",
                content_obj={"text": text},
                reply_id=reply_id,
            )
            reply_id = ""  # 仅首条回复引用原消息
        for kind, ref in media:
            if kind == "image":
                image_key = await self._upload_image(ref)
                last_res = await self._send_raw(
                    receive_id_type=receive_id_type,
                    receive_id=receive_id,
                    msg_type="image",
                    content_obj={"image_key": image_key},
                    reply_id=reply_id,
                )
            elif kind == "voice":
                file_key = await self._upload_file("voice", ref)
                last_res = await self._send_raw(
                    receive_id_type=receive_id_type,
                    receive_id=receive_id,
                    msg_type="audio",
                    content_obj={"file_key": file_key},
                    reply_id=reply_id,
                )
            else:
                file_key = await self._upload_file(kind, ref)
                last_res = await self._send_raw(
                    receive_id_type=receive_id_type,
                    receive_id=receive_id,
                    msg_type="file",
                    content_obj={"file_key": file_key},
                    reply_id=reply_id,
                )
            reply_id = ""
        return last_res

    # ============ 能力透传 ============

    async def _download_resource_data_uri(self, file_id: str) -> dict[str, Any]:
        parts = file_id.split(":", 2)
        if len(parts) != 3 or parts[1] not in ("image", "file"):
            return {"file_id": file_id, "url": file_id}
        message_id, rtype, file_key = parts
        raw, content_type = await self._api(
            "GET",
            f"/open-apis/im/v1/messages/{message_id}/resources/{file_key}",
            params={"type": rtype},
            raw_response=True,
        )
        mime = (content_type.split(";", 1)[0] or "").strip() or _guess_mime(
            raw, "image/png" if rtype == "image" else "application/octet-stream"
        )
        b64 = base64.b64encode(raw).decode("ascii")
        data_uri = f"data:{mime};base64,{b64}"
        return {"file_id": file_id, "url": data_uri, "base64": b64, "mime": mime}

    async def call_api(self, action: str, params: dict | None = None, timeout: float = 30) -> dict:
        params = dict(params or {})
        for hook in list(self._api_call_hooks):
            try:
                modified = hook(action, dict(params))
                if asyncio.iscoroutine(modified) or hasattr(modified, "__await__"):
                    modified = await modified
                if modified is not None:
                    params = modified
            except Exception:
                logger.exception("平台接口调用钩子异常: %s", action)
                raise

        if action in ("send_private_msg", "send_group_msg"):
            detail_type = "group" if action == "send_group_msg" else "private"
            key = "group_id" if detail_type == "group" else "user_id"
            return await self.send_msg(detail_type, params.get(key, 0), params.get("message", ""))

        if action in ("get_image", "get_file"):
            ref = str(params.get("file_id") or params.get("file") or params.get("url") or "")
            if not ref:
                return {}
            if ref.startswith(("http://", "https://", "data:")):
                return {"file_id": ref, "url": ref}
            return await self._download_resource_data_uri(ref)

        if action == "get_group_info":
            raw_gid = params.get("group_id")
            try:
                chat_id = (
                    str(raw_gid)
                    if str(raw_gid).startswith("oc_")
                    else self._group_raw_by_id.get(int(raw_gid or 0), "")
                )
            except (TypeError, ValueError):
                chat_id = ""
            if not chat_id:
                return {}
            body = await self._api("GET", f"/open-apis/im/v1/chats/{chat_id}")
            data = body.get("data") or {}
            return {
                "group_id": self._map_group_id(chat_id),
                "group_name": str(data.get("name") or f"飞书群({chat_id})"),
                "chat_id": chat_id,
            }

        if action == "delete_msg":
            msg_id = str(params.get("message_id") or "")
            if not msg_id:
                raise ValueError("delete_msg 缺少 message_id")
            return cast(
                dict[str, Any], await self._api("DELETE", f"/open-apis/im/v1/messages/{msg_id}")
            )

        if action in _UNSUPPORTED_OB_ACTIONS or action.startswith(
            ("set_group_", "get_group_member_", "set_friend_", "get_friend_")
        ):
            raise NotImplementedError(f"飞书适配器不支持 OneBot 动作: {action}")

        if action.startswith("/"):
            method = str(params.pop("_method", "POST")).upper()
            query = params.pop("_params", None)
            return cast(
                dict[str, Any],
                await self._api(method, action, params=query, json_body=params or None),
            )

        raise NotImplementedError(
            f"飞书适配器不识别动作: {action}；如需直调开放平台接口，"
            '请用 call_api("/open-apis/...", {"_method": "GET", ...})'
        )
