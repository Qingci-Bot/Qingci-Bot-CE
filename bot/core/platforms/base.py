# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""平台适配器抽象基类

定义多平台接入的统一契约。平台适配器负责：
1. 建立/维持与平台的连接（WebSocket / 长轮询 / webhook）
2. 将平台事件归一化为 OneBot-11 兼容事件 dict 并上报
3. 将 Bot 的发送请求转换为平台 API 调用

新增平台步骤：
- 继承 PlatformAdapter，实现 start/stop/is_connected/send_msg
- 在 bot/core/platforms/__init__.py 导出
- 在 config.yaml 的 platforms 节注册（enabled + 平台参数）
"""

import asyncio
import base64
import hashlib
import inspect
import logging
import mimetypes
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..events import EventContractError, validate_v12_event

logger = logging.getLogger("qingci-bot.platforms")

#: 除默认 OneBot 11（``onebot``）外的扩展平台注册名（单一事实源）
EXTRA_PLATFORM_NAMES: tuple[str, ...] = ("onebot12", "telegram", "qq", "feishu")


class PlatformNotConfigured(RuntimeError):
    """平台缺少必要凭据/配置，因而无法启动。

    与「真实故障」区分：未配置是用户还没填 AppID / Token 之类的正常状态，
    应当以 warning 提示并给出配置指引，而不是打 ERROR + traceback 让人以为崩溃。
    """


class PlatformAdapter:
    """平台适配器基类（所有平台统一契约）"""

    #: 最近一次启动失败/未启用的原因；启动成功时清空。供 /api/bot/status 上报
    _start_error: str = ""

    #: 平台标识（事件 dict 的 platform 字段，如 onebot / telegram）
    name: str = "base"
    #: 展示名（日志/WebUI 使用）
    display_name: str = "Base"
    # ---- 能力面：核心代码按能力分支而非按平台名分支 ----
    #: 是否支持加好友/加群请求审批（approve_request）
    supports_request_approval: bool = False
    #: 是否支持媒体上传（file_id 解析/上传；false 时图片段降级为 URL 直发）
    supports_media_upload: bool = False
    #: 是否支持 @ 触发（v11 at / v12 mention；false 时命令不依赖 @bot 前缀）
    supports_at_trigger: bool = True

    def __init__(self) -> None:
        self._event_handlers: list[Callable] = []
        self._metaevent_handlers: list[Callable] = []
        self._connect_handlers: list[Callable] = []
        self._disconnect_handlers: list[Callable] = []
        self._reconnect_handlers: list[Callable] = []
        self._api_call_hooks: list[Callable] = []

    # ============ 生命周期（子类实现） ============

    async def start(self) -> None:
        """启动平台连接"""
        raise NotImplementedError

    async def stop(self) -> None:
        """停止平台连接"""
        raise NotImplementedError

    @property
    def is_connected(self) -> bool:
        """平台连接是否在线"""
        return False

    @property
    def last_heartbeat(self) -> float:
        """最近心跳时间（epoch 秒），无心跳机制返回 0"""
        return 0.0

    def status_info(self) -> dict:
        """扩展平台状态字段（各平台覆盖补充，合并进 get_status 的 platforms 项）"""
        return {}

    # ============ 事件上报（子类调用） ============

    def on_event(self, handler: Callable) -> None:
        """注册事件处理器（事件 dict 上报目标）"""
        if handler not in self._event_handlers:
            self._event_handlers.append(handler)

    def on_metaevent(self, handler: Callable) -> None:
        """注册元事件处理器（heartbeat/lifecycle 等）"""
        if handler not in self._metaevent_handlers:
            self._metaevent_handlers.append(handler)

    def on_connect(self, handler: Callable) -> None:
        """注册连接建立回调"""
        if handler not in self._connect_handlers:
            self._connect_handlers.append(handler)

    def on_disconnect(self, handler: Callable) -> None:
        """注册断连回调"""
        if handler not in self._disconnect_handlers:
            self._disconnect_handlers.append(handler)

    def on_reconnect(self, handler: Callable) -> None:
        """注册重连回调"""
        if handler not in self._reconnect_handlers:
            self._reconnect_handlers.append(handler)

    def on_api_call(self, handler: Callable) -> None:
        """注册平台接口调用钩子（每次 call_api 前触发，可改写参数）"""
        if handler not in self._api_call_hooks:
            self._api_call_hooks.append(handler)

    async def emit_event(self, event: dict) -> None:
        """向 Bot 上报一个事件（子类归一化后调用）

        自动补充 platform 字段；异常隔离，单个处理器异常不影响其余。
        v12 事件在边界做一次非阻断结构检查：缺核心字段只告警、不丢事件
        （协议端实现差异大，强制校验会改变现有行为）。
        """
        if "platform" not in event:
            event = dict(event)
            event["platform"] = self.name
        if event.get("type"):
            try:
                validate_v12_event(event, required=("type", "detail_type"))
            except EventContractError as exc:
                logger.warning(
                    "平台 %s 上报的 v12 事件结构不完整: %s（已原样转发）",
                    self.name,
                    exc,
                )
        for handler in list(self._event_handlers):
            try:
                res = handler(event)
                if inspect.isawaitable(res):
                    await res
            except Exception:
                logger.exception(f"平台事件处理器异常: {self.name}")

    async def emit_metaevent(self, event: dict) -> None:
        """上报元事件（heartbeat/lifecycle）"""
        if "platform" not in event:
            event = dict(event)
            event["platform"] = self.name
        for handler in list(self._metaevent_handlers):
            try:
                res = handler(event)
                if inspect.isawaitable(res):
                    await res
            except Exception:
                logger.exception(f"平台元事件处理器异常: {self.name}")

    async def _trigger(self, handlers: list[Callable]) -> None:
        """触发连接状态回调（异常隔离）"""
        for cb in list(handlers):
            try:
                res = cb()
                if inspect.isawaitable(res):
                    await res
            except Exception:
                logger.exception(f"平台状态回调异常: {self.name}")

    async def _run_api_call_hooks(self, action: str, params: dict | None = None) -> dict:
        """执行平台接口调用钩子（on_calling_api），返回最终 params。

        钩子返回新 dict 时替换原参数；返回 None 保留原参数；主动 raise 会上抛
        以阻止该次 API 调用。
        """
        resolved = dict(params or {})
        for hook in list(self._api_call_hooks):
            try:
                modified = hook(action, dict(resolved))
                if inspect.isawaitable(modified):
                    modified = await modified
                if modified is not None:
                    resolved = modified
            except Exception:
                logger.exception("平台接口调用钩子异常: %s", action)
                raise
        return resolved

    async def notify_connected(self) -> None:
        await self._trigger(self._connect_handlers)

    async def notify_disconnected(self) -> None:
        await self._trigger(self._disconnect_handlers)

    async def notify_reconnected(self) -> None:
        await self._trigger(self._reconnect_handlers)

    # ============ 发送与能力（子类实现） ============

    async def send_msg(self, message_type: str, target_id: int, message: str | list) -> dict:
        """发送消息（平台统一入口）

        OneBot 12 迁移（方案 A）：message 可为文本或 v12 段数组
        （{type, data}，媒体用 file_id）。平台负责将段数组转换为
        自身 API 调用；v11 平台先将段数组序列化为 CQ 码。

        Args:
            message_type: group / private
            target_id: 群号或用户号（Telegram 为 chat_id）
            message: 文本内容或 v12 段数组
        """
        raise NotImplementedError

    async def call_api(self, action: str, params: dict | None = None, timeout: float = 30) -> dict:
        """调用平台能力（透传）

        Args:
            action: 平台 API 名（OneBot action 或 Telegram 方法名）
            params: 参数
            timeout: 超时秒数
        """
        raise NotImplementedError(f"平台 {self.name} 不支持 API: {action}")

    async def approve_request(
        self,
        flag: str,
        approve: bool,
        request_type: str = "friend",
        sub_type: str = "",
    ) -> dict:
        """审批加好友/加群请求（supports_request_approval=True 时实现）

        各平台映射到自身 action（OneBot 11 的 set_*_add_request、
        OneBot 12 的 friend_request.handle / group_request.handle）。
        调用方应在能力面检查后调用；不支持的平台由基类抛 NotImplementedError。
        """
        raise NotImplementedError(f"平台 {self.name} 不支持请求审批")

    # ============ OneBot 常用动作便捷封装 ============

    def _api_action(self, action: str) -> str:
        """平台动作名映射：默认 OneBot 11 命名；OneBot 12 覆写为 v12 命名

        便捷方法统一以 v11 动作名书写，经此钩子映射到平台实际动作名
        （OneBot 12 为 `group.kick` 等点分命名空间）。
        """
        return action

    async def set_group_kick(
        self, group_id: int, user_id: int, reject_add_request: bool = False
    ) -> dict:
        """移出群成员（OneBot action: set_group_kick / group.kick）"""
        return await self.call_api(
            self._api_action("set_group_kick"),
            {
                "group_id": int(group_id),
                "user_id": int(user_id),
                "reject_add_request": bool(reject_add_request),
            },
        )

    async def set_group_ban(self, group_id: int, user_id: int, duration: int = 0) -> dict:
        """群禁言（duration=0 解除禁言；OneBot action: set_group_ban / group.ban）"""
        return await self.call_api(
            self._api_action("set_group_ban"),
            {"group_id": int(group_id), "user_id": int(user_id), "duration": int(duration)},
        )

    async def set_group_whole_ban(self, group_id: int, enable: bool = True) -> dict:
        """全体禁言 / 解除（OneBot action: set_group_whole_ban / group.whole_ban）"""
        return await self.call_api(
            self._api_action("set_group_whole_ban"),
            {"group_id": int(group_id), "enable": bool(enable)},
        )

    async def set_group_admin(self, group_id: int, user_id: int, enable: bool = True) -> dict:
        """设置 / 取消群管理员（OneBot action: set_group_admin / group.set_admin）"""
        return await self.call_api(
            self._api_action("set_group_admin"),
            {"group_id": int(group_id), "user_id": int(user_id), "enable": bool(enable)},
        )

    async def set_group_card(self, group_id: int, user_id: int, card: str = "") -> dict:
        """设置群名片（card 为空清除；OneBot action: set_group_card / group.set_card）"""
        return await self.call_api(
            self._api_action("set_group_card"),
            {"group_id": int(group_id), "user_id": int(user_id), "card": str(card)},
        )

    async def set_group_name(self, group_id: int, name: str) -> dict:
        """设置群名（OneBot action: set_group_name / group.set_name）"""
        return await self.call_api(
            self._api_action("set_group_name"), {"group_id": int(group_id), "group_name": str(name)}
        )

    async def get_group_member_list(self, group_id: int) -> dict:
        """获取群成员列表（OneBot action: get_group_member_list / group.get_member_list）"""
        return await self.call_api(
            self._api_action("get_group_member_list"), {"group_id": int(group_id)}
        )

    async def get_group_member_info(self, group_id: int, user_id: int) -> dict:
        """获取群成员信息（OneBot action: get_group_member_info / group.get_member_info）"""
        return await self.call_api(
            self._api_action("get_group_member_info"),
            {"group_id": int(group_id), "user_id": int(user_id)},
        )

    # ============ 工具 ============

    @staticmethod
    def _safe_int(value: Any, default: int = 0) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _safe_str(value: Any, default: str = "") -> str:
        return str(value) if value is not None else default


def make_platform(platform_cfg: Any) -> PlatformAdapter | None:
    """按配置创建平台适配器实例

    配置节（config.yaml platforms.<name>）：
        telegram:
          enabled: false
          token: ""
          poll_interval: 1.0

    Returns:
        适配器实例；平台未启用/未知返回 None
    """
    name = getattr(platform_cfg, "name", "") or ""
    enabled = bool(getattr(platform_cfg, "enabled", False))
    if not enabled:
        return None
    if name == "telegram":
        from .telegram import TelegramAdapter

        return TelegramAdapter(
            token=str(getattr(platform_cfg, "token", "") or ""),
            poll_interval=float(getattr(platform_cfg, "poll_interval", 1.0) or 1.0),
            request_timeout=float(getattr(platform_cfg, "request_timeout", 40.0) or 40.0),
            max_retries=int(getattr(platform_cfg, "max_retries", 0) or 0),
        )
    if name == "onebot12":
        from .onebot12 import OneBot12Adapter

        return OneBot12Adapter(
            host=str(getattr(platform_cfg, "host", "127.0.0.1") or "127.0.0.1"),
            port=int(getattr(platform_cfg, "port", 3002) or 3002),
            access_token=str(getattr(platform_cfg, "access_token", "") or ""),
            enabled=enabled,
        )
    if name == "qq":
        from .qq import QQAdapter

        return QQAdapter(
            app_id=str(getattr(platform_cfg, "app_id", "") or ""),
            app_secret=str(getattr(platform_cfg, "app_secret", "") or ""),
            sandbox=bool(getattr(platform_cfg, "sandbox", False)),
            intents=int(getattr(platform_cfg, "intents", 1 << 25) or (1 << 25)),
            api_base=str(getattr(platform_cfg, "api_base", "") or ""),
            request_timeout=float(getattr(platform_cfg, "request_timeout", 30.0) or 30.0),
            max_retries=int(getattr(platform_cfg, "max_retries", 2) or 0),
        )
    if name == "feishu":
        from .feishu import FeishuAdapter

        return FeishuAdapter(
            app_id=str(getattr(platform_cfg, "app_id", "") or ""),
            app_secret=str(getattr(platform_cfg, "app_secret", "") or ""),
            domain=str(getattr(platform_cfg, "domain", "feishu") or "feishu"),
            api_base=str(getattr(platform_cfg, "api_base", "") or ""),
            request_timeout=float(getattr(platform_cfg, "request_timeout", 30.0) or 30.0),
            max_retries=int(getattr(platform_cfg, "max_retries", 2) or 0),
        )
    logger.warning(f"未知的平台适配器: {name}")
    return None


def build_extra_platforms(
    platforms_cfg: Any,
    *,
    factory: Callable[[Any], PlatformAdapter | None] | None = None,
    log_registered: bool = False,
) -> dict[str, PlatformAdapter]:
    """按 ``EXTRA_PLATFORM_NAMES`` 创建所有已启用的扩展平台适配器。"""
    creator = factory or make_platform
    adapters: dict[str, PlatformAdapter] = {}
    for attr in EXTRA_PLATFORM_NAMES:
        cfg = getattr(platforms_cfg, attr, None)
        if cfg is None or not getattr(cfg, "enabled", False):
            continue
        adapter = creator(cfg)
        if adapter is not None:
            adapters[adapter.name] = adapter
            if log_registered:
                logger.info(f"平台适配器已注册: {adapter.display_name} ({adapter.name})")
    return adapters


def stable_hash_id(prefix: str, raw_id: str) -> int:
    """blake2b 带类型前缀的稳定 63 位正整数哈希（重启后保持不变）。"""
    if not raw_id:
        return 0
    digest = hashlib.blake2b(f"{prefix}:{raw_id}".encode(), digest_size=8).digest()
    return (int.from_bytes(digest, "big") & 0x7FFF_FFFF_FFFF_FFFF) or 1


def lru_put(cache: OrderedDict[Any, Any], key: Any, value: Any, limit: int) -> None:
    """写入有界 OrderedDict 并按 LRU 淘汰最旧条目。"""
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > limit:
        cache.popitem(last=False)


def guess_mime(data: bytes, fallback: str = "application/octet-stream") -> str:
    """按文件魔数推断常见图片 / 音频 MIME 类型。"""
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


def decode_inline_or_file_media(
    ref: str, *, default_name: str = ""
) -> tuple[bytes, str, str] | None:
    """解析 ``base64://``、``data:`` URI 或本地文件路径为 ``(bytes, filename, mime)``。

    非内联且非本地存在文件时返回 ``None``，由调用方决定是否按 URL 下载、
    当作平台 file_id 透传或抛出平台特定错误。
    """
    if ref.startswith("base64://"):
        return base64.b64decode(ref[len("base64://") :]), default_name, ""
    if ref.startswith("data:"):
        header, _, payload = ref.partition(",")
        mime = header[len("data:") :].split(";", 1)[0].strip()
        return base64.b64decode(payload), default_name, mime
    path = Path(ref)
    if path.is_file():
        return path.read_bytes(), path.name, mimetypes.guess_type(path.name)[0] or ""
    return None


async def cancel_and_await(task: asyncio.Task | None) -> None:
    """取消并等待后台任务结束（幂等，忽略 CancelledError）"""
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass
