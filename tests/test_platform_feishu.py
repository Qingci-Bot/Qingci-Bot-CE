# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""飞书 / Lark 官方平台适配器（FeishuAdapter）单元测试"""

from __future__ import annotations

import asyncio
import base64
import gzip
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from bot.audio.transcode import transcode_for_platform
from bot.config import FeishuConfig
from bot.core.platforms.base import PlatformNotConfigured, make_platform
from bot.core.platforms.feishu import (
    API_BASE_FEISHU,
    API_BASE_LARK,
    FRAME_METHOD_CONTROL,
    FRAME_METHOD_DATA,
    FeishuAdapter,
    FeishuAuthError,
    FeishuFrame,
    FeishuHeader,
    _encode_tag,
    _encode_varint,
    _stable_id,
    decode_frame,
    encode_frame,
)
from bot.instances import (
    PLATFORM_DEFAULT_OVERLAY,
    SUPPORTED_PLATFORMS,
    _apply_platform_overlay,
    instance_adapters,
)

os.environ.setdefault("QINGCI_TEST", "1")


def _make_adapter(**kwargs: Any) -> FeishuAdapter:
    return FeishuAdapter(
        app_id=kwargs.pop("app_id", "cli_test_app"),
        app_secret=kwargs.pop("app_secret", "sec_test_123"),
        **kwargs,
    )


def _mock_transport(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ──────────────────────────────────────────────────────────────────
# pbbp2 Protobuf 编解码
# ──────────────────────────────────────────────────────────────────


def test_pbbp2_frame_roundtrip_and_unknown_field_skip():
    original = FeishuFrame(
        seq_id=123456789,
        log_id=987654321,
        service=33554909,
        method=FRAME_METHOD_DATA,
        headers=[
            FeishuHeader("type", "event"),
            FeishuHeader("message_id", "om_abc"),
            FeishuHeader("sum", "1"),
            FeishuHeader("seq", "0"),
        ],
        payload_encoding="gzip",
        payload_type="application/json",
        payload=gzip.compress(b'{"hello":"feishu"}'),
        log_id_new="trace-xyz",
    )
    raw = encode_frame(original)
    # 末尾附加未知字段（varint field 15 + 64bit field 16 + 32bit field 17 + bytes field 18）
    extended = (
        raw
        + _encode_tag(15, 0)
        + _encode_varint(42)
        + _encode_tag(16, 1)
        + b"\x00" * 8
        + _encode_tag(17, 5)
        + b"\x00" * 4
        + _encode_tag(18, 2)
        + _encode_varint(2)
        + b"ok"
    )
    decoded = decode_frame(extended)
    assert decoded.seq_id == original.seq_id
    assert decoded.log_id == original.log_id
    assert decoded.service == original.service
    assert decoded.method == FRAME_METHOD_DATA
    assert decoded.header_dict() == original.header_dict()
    assert decoded.payload_encoding == "gzip"
    assert decoded.payload_type == "application/json"
    assert gzip.decompress(decoded.payload) == b'{"hello":"feishu"}'
    assert decoded.log_id_new == "trace-xyz"


def test_domain_resolution_and_make_platform():
    cfg_cn = FeishuConfig(enabled=True, app_id="cli_a", app_secret="sec_a", domain="feishu")
    a_cn = make_platform(cfg_cn)
    assert isinstance(a_cn, FeishuAdapter)
    assert a_cn.api_base == API_BASE_FEISHU

    cfg_intl = FeishuConfig(enabled=True, app_id="cli_b", app_secret="sec_b", domain="lark")
    a_intl = make_platform(cfg_intl)
    assert isinstance(a_intl, FeishuAdapter)
    assert a_intl.api_base == API_BASE_LARK

    cfg_custom = FeishuConfig(
        enabled=True, app_id="cli_c", app_secret="sec_c", api_base="https://feishu.internal/"
    )
    a_custom = make_platform(cfg_custom)
    assert isinstance(a_custom, FeishuAdapter)
    assert a_custom.api_base == "https://feishu.internal"


# ──────────────────────────────────────────────────────────────────
# 鉴权 / WS 端点 / 分片 / ACK / 心跳
# ──────────────────────────────────────────────────────────────────


async def test_token_cache_refresh_missing_creds_and_auth_error():
    empty = FeishuAdapter(app_id="", app_secret="")
    with pytest.raises(PlatformNotConfigured):
        await empty.start()
    with pytest.raises(PlatformNotConfigured):
        await empty._get_token()

    calls = 0

    def _handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"code": 0, "msg": "ok", "tenant_access_token": f"tok-{calls}", "expire": 7200},
        )

    adapter = _make_adapter()
    adapter._http = _mock_transport(_handler)
    assert await adapter._get_token() == "tok-1"
    assert await adapter._get_token() == "tok-1"  # 命中缓存
    assert calls == 1
    assert await adapter._get_token(force_refresh=True) == "tok-2"
    assert calls == 2

    # 鉴权错误码抛 FeishuAuthError
    adapter._http = _mock_transport(
        lambda _r: httpx.Response(200, json={"code": 10014, "msg": "app secret invalid"})
    )
    with pytest.raises(FeishuAuthError):
        await adapter._get_token(force_refresh=True)


async def test_fetch_ws_endpoint_and_frame_ack_pong_fragments():
    adapter = _make_adapter()
    adapter._bot_open_id = "ou_bot"
    adapter._bot_name = "青瓷助手"
    adapter._http = _mock_transport(
        lambda req: httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "URL": "wss://msg-frontier.feishu.cn/ws/v2?service_id=33554909",
                    "ClientConfig": {"PingInterval": 90},
                },
            },
        )
    )
    ws_url = await adapter._fetch_ws_endpoint()
    assert ws_url.startswith("wss://")
    assert adapter._service_id == 33554909
    assert adapter._ping_interval == 90.0

    sent: list[bytes] = []

    class _FakeWS:
        async def send(self, data: bytes) -> None:
            sent.append(data)

    ws = _FakeWS()

    # Pong 控制帧更新 last_heartbeat 与 PingInterval
    pong = encode_frame(
        FeishuFrame(
            method=FRAME_METHOD_CONTROL,
            headers=[FeishuHeader("type", "pong")],
            payload=json.dumps({"PingInterval": 45}).encode(),
        )
    )
    await adapter._handle_raw_frame(ws, pong)
    assert adapter.last_heartbeat > 0
    assert adapter._ping_interval == 45.0

    # 分片 + gzip 事件帧：收齐后回发 ACK 并异步派发归一化事件
    received: list[dict[str, Any]] = []

    async def _on_event(evt: dict[str, Any]) -> None:
        received.append(evt)

    adapter.on_event(_on_event)
    event_body = {
        "header": {"event_id": "evt_1", "event_type": "im.message.receive_v1"},
        "event": {
            "sender": {"sender_type": "user", "sender_id": {"open_id": "ou_alice"}},
            "message": {
                "message_id": "om_1",
                "chat_id": "oc_grp1",
                "chat_type": "group",
                "message_type": "text",
                "content": json.dumps({"text": "@_user_1 你好"}),
                "mentions": [{"key": "@_user_1", "name": "青瓷助手", "id": {"open_id": "ou_bot"}}],
                "create_time": "1700000000000",
            },
        },
    }
    gz_payload = gzip.compress(json.dumps(event_body).encode())
    mid = len(gz_payload) // 2
    for seq, part in enumerate((gz_payload[:mid], gz_payload[mid:])):
        frame = FeishuFrame(
            seq_id=7,
            log_id=9,
            service=33554909,
            method=FRAME_METHOD_DATA,
            headers=[
                FeishuHeader("type", "event"),
                FeishuHeader("message_id", "frag_1"),
                FeishuHeader("sum", "2"),
                FeishuHeader("seq", str(seq)),
            ],
            payload_encoding="gzip",
            payload=part,
        )
        await adapter._handle_raw_frame(ws, encode_frame(frame))

    # 等待异步派发完成
    await asyncio.gather(*list(adapter._bg_tasks))

    # 校验 ACK 帧
    assert len(sent) == 1
    ack = decode_frame(sent[0])
    assert ack.seq_id == 7
    assert ack.log_id == 9
    assert "biz_rt" in ack.header_dict()
    assert json.loads(ack.payload.decode()) == {"code": 200}

    # 校验归一化事件
    assert len(received) == 1
    evt = received[0]
    assert evt["platform"] == "feishu"
    assert evt["detail_type"] == "group"
    assert evt["is_at_bot"] is True
    assert evt["alt_message"] == "你好"
    assert evt["message"][0]["type"] == "mention"
    assert evt["user_id"] == _stable_id("feishu_user", "ou_alice")
    assert evt["group_id"] == _stable_id("feishu_chat", "oc_grp1")


# ──────────────────────────────────────────────────────────────────
# 事件归一化（去重、自身过滤、post/image/audio/file/reply）
# ──────────────────────────────────────────────────────────────────


def test_normalize_event_dedup_self_and_rich_types():
    adapter = _make_adapter()
    adapter._bot_open_id = "ou_bot"

    def _wrap(
        event_id: str,
        msg_type: str,
        content: dict[str, Any],
        *,
        sender_type: str = "user",
        sender_open_id: str = "ou_bob",
        parent_id: str = "",
        chat_type: str = "p2p",
    ) -> dict[str, Any]:
        return {
            "header": {"event_id": event_id, "event_type": "im.message.receive_v1"},
            "event": {
                "sender": {"sender_type": sender_type, "sender_id": {"open_id": sender_open_id}},
                "message": {
                    "message_id": f"om_{event_id}",
                    "chat_id": "oc_chat",
                    "chat_type": chat_type,
                    "message_type": msg_type,
                    "content": json.dumps(content, ensure_ascii=False),
                    "parent_id": parent_id,
                },
            },
        }

    # 忽略自身消息与非 im.message.receive_v1
    assert adapter.normalize_event({"header": {"event_type": "other"}}) is None
    assert adapter.normalize_event(_wrap("s1", "text", {"text": "hi"}, sender_type="app")) is None
    assert (
        adapter.normalize_event(_wrap("s2", "text", {"text": "hi"}, sender_open_id="ou_bot"))
        is None
    )

    # 富文本 post + reply 引用
    post_evt = adapter.normalize_event(
        _wrap(
            "p1",
            "post",
            {
                "zh_cn": {
                    "title": "标题",
                    "content": [
                        [
                            {"tag": "text", "text": "你好 "},
                            {"tag": "at", "user_id": "ou_bot"},
                            {"tag": "img", "image_key": "img_k1"},
                        ]
                    ],
                }
            },
            parent_id="om_parent",
            chat_type="group",
        )
    )
    assert post_evt is not None
    assert post_evt["is_at_bot"] is True
    assert post_evt["message"][0] == {"type": "reply", "data": {"message_id": "om_parent"}}
    assert any(
        s == {"type": "image", "data": {"file_id": "om_p1:image:img_k1"}}
        for s in post_evt["message"]
    )
    # 重复 event_id 去重
    assert adapter.normalize_event(_wrap("p1", "text", {"text": "dup"})) is None

    # audio / file / media
    audio_evt = adapter.normalize_event(_wrap("a1", "audio", {"file_key": "fk_audio"}))
    assert audio_evt is not None
    assert audio_evt["message"] == [{"type": "voice", "data": {"file_id": "om_a1:file:fk_audio"}}]
    file_evt = adapter.normalize_event(
        _wrap("f1", "file", {"file_key": "fk_doc", "file_name": "a.pdf"})
    )
    assert file_evt is not None
    assert file_evt["message"] == [
        {"type": "file", "data": {"file_id": "om_f1:file:fk_doc", "name": "a.pdf"}}
    ]


# ──────────────────────────────────────────────────────────────────
# 出站发送 / 媒体上传 / call_api / 资源下载
# ──────────────────────────────────────────────────────────────────


async def test_send_msg_text_reply_media_and_raw_ids():
    requests: list[tuple[str, str, dict[str, Any] | None]] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/open-apis/auth/v3/tenant_access_token/internal":
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "t-ok", "expire": 7200}
            )
        if path == "/open-apis/im/v1/images":
            requests.append((req.method, path, None))
            return httpx.Response(200, json={"code": 0, "data": {"image_key": "img_up_1"}})
        if path == "/open-apis/im/v1/files":
            requests.append((req.method, path, None))
            return httpx.Response(200, json={"code": 0, "data": {"file_key": "file_up_1"}})
        body = json.loads(req.content.decode()) if req.content else None
        requests.append((req.method, str(req.url), body))
        return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_sent"}})

    adapter = _make_adapter()
    adapter._http = _mock_transport(_handler)

    # 1) 原始 oc_ chat_id 回复 + 图片
    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n1234").decode()
    await adapter.send_msg(
        "group",
        "oc_room_1",
        [
            {"type": "reply", "data": {"message_id": "om_origin"}},
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file_id": f"base64://{png_b64}"}},
        ],
    )
    assert requests[0][1].endswith("/open-apis/im/v1/messages/om_origin/reply")
    assert requests[0][2]["msg_type"] == "text"
    assert requests[1][1] == "/open-apis/im/v1/images"
    assert requests[2][2]["msg_type"] == "image"
    assert json.loads(requests[2][2]["content"]) == {"image_key": "img_up_1"}

    # 2) 语音 + 原始 ou_ open_id 直发
    requests.clear()
    await adapter.send_msg(
        "private",
        "ou_user_1",
        [{"type": "voice", "data": {"file": "base64://" + base64.b64encode(b"OggS123").decode()}}],
    )
    assert requests[0][1] == "/open-apis/im/v1/files"
    assert "receive_id_type=open_id" in requests[1][1]
    assert requests[1][2]["msg_type"] == "audio"
    assert json.loads(requests[1][2]["content"]) == {"file_key": "file_up_1"}


async def test_call_api_resources_group_delete_passthrough_and_hooks():
    def _handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/open-apis/auth/v3/tenant_access_token/internal":
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "t-ok", "expire": 7200}
            )
        if path == "/open-apis/im/v1/messages/om_1/resources/img_k":
            return httpx.Response(
                200, content=b"\x89PNG\r\n\x1a\npng", headers={"content-type": "image/png"}
            )
        if path == "/open-apis/im/v1/chats/oc_grp1":
            return httpx.Response(200, json={"code": 0, "data": {"name": "研发群"}})
        if path == "/open-apis/im/v1/messages/om_del" and req.method == "DELETE":
            return httpx.Response(200, json={"code": 0})
        if path == "/open-apis/custom/ping":
            return httpx.Response(200, json={"code": 0, "ok": True})
        return httpx.Response(404, json={"code": 404, "msg": "not found"})

    adapter = _make_adapter()
    adapter._http = _mock_transport(_handler)
    gid = adapter._map_group_id("oc_grp1")

    hook_seen: list[str] = []
    adapter.on_api_call(lambda action, params: hook_seen.append(action) or params)

    img = await adapter.call_api("get_image", {"file_id": "om_1:image:img_k"})
    assert img["url"].startswith("data:image/png;base64,")

    info = await adapter.call_api("get_group_info", {"group_id": gid})
    assert info["group_name"] == "研发群"
    assert info["chat_id"] == "oc_grp1"

    del_res = await adapter.call_api("delete_msg", {"message_id": "om_del"})
    assert del_res["code"] == 0

    raw_res = await adapter.call_api("/open-apis/custom/ping", {"_method": "GET"})
    assert raw_res["ok"] is True

    assert "get_image" in hook_seen

    with pytest.raises(NotImplementedError):
        await adapter.call_api("set_group_ban", {"group_id": gid, "user_id": 1})
    with pytest.raises(NotImplementedError):
        await adapter.call_api("unknown_action")


# ──────────────────────────────────────────────────────────────────
# 实例覆盖 / 转码回退 / 向导 API 联动
# ──────────────────────────────────────────────────────────────────


async def test_instances_transcode_and_wizard_feishu_support(tmp_path, monkeypatch):
    assert "feishu" in SUPPORTED_PLATFORMS
    assert PLATFORM_DEFAULT_OVERLAY["feishu"]["platforms"]["feishu"]["enabled"] is True

    inst_root = tmp_path / "instances"
    inst_dir = inst_root / "fs_bot"
    inst_dir.mkdir(parents=True)
    cfg_file = inst_dir / "config.yaml"
    cfg_file.write_text(yaml.safe_dump({"onebot": {"enabled": True}}), encoding="utf-8")
    _apply_platform_overlay(cfg_file, "feishu")
    monkeypatch.setattr("bot.instances.instance_path", lambda _name: inst_dir)
    adapters = instance_adapters("fs_bot")
    assert adapters["feishu"] is True
    assert adapters["onebot"] is False

    # 转码在无转码器时安全回退原格式（不抛异常）
    async def _fail_ogg(*_a: Any, **_kw: Any) -> bytes:
        from bot.audio.transcode import AudioTranscodeError

        raise AudioTranscodeError("no encoder")

    monkeypatch.setattr("bot.audio.transcode.audio_to_ogg_opus", _fail_ogg)
    out, ext = await transcode_for_platform(b"ID3mp3", "mp3", "feishu")
    assert out == b"ID3mp3" and ext == "mp3"

    # 向导 API 支持 platform=feishu
    from api.auth import set_config_path
    from api.routes import config as cfg_route
    from api.server import create_app

    wiz_cfg = tmp_path / "config.yaml"
    wiz_cfg.write_text(
        yaml.safe_dump({"api_key": "", "bot": {"admin_users": []}}), encoding="utf-8"
    )
    set_config_path(wiz_cfg)
    cfg_route._fallback_cfg = None
    cfg_route._fallback_path = None

    app = create_app()
    with TestClient(app) as client:
        resp_bad = client.post("/api/config/wizard", json={"platform": "feishu", "skip_llm": True})
        assert resp_bad.status_code == 400

        resp_ok = client.post(
            "/api/config/wizard",
            json={
                "platform": "feishu",
                "feishu_app_id": "cli_wiz",
                "feishu_app_secret": "sec_wiz",
                "feishu_domain": "lark",
                "skip_llm": True,
            },
        )
        assert resp_ok.status_code == 200
        saved = yaml.safe_load(Path(wiz_cfg).read_text(encoding="utf-8"))
        assert saved["platforms"]["feishu"]["enabled"] is True
        assert saved["platforms"]["feishu"]["app_id"] == "cli_wiz"
        assert saved["platforms"]["feishu"]["domain"] == "lark"
        assert saved["onebot"]["enabled"] is False
