# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""Agent 富媒体工具附件通道测试（image_generate / voice_speak / ChatPlugin / ChatLab WS）"""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bot.audio import VoiceService
from bot.config import AppConfig, LLMConfig, VoiceConfig
from bot.llm.adapter import ChatResult
from bot.llm.manager import LLMManager
from bot.llm.tools import (
    ChatCallContext,
    ToolRegistry,
    add_reply_attachment,
    current_chat_context,
    get_reply_attachments,
)
from bot.plugin.builtin.chat import ChatPlugin
from bot.plugin.matcher import MatcherContext


def test_reply_attachment_helpers_and_limit():
    """附件通道校验格式、遵守数量上限，并在无上下文时安全返回"""
    assert add_reply_attachment({"type": "image", "data": {"file": "a"}}) is False
    assert get_reply_attachments() == []

    ctx = ChatCallContext(session_key="private:1", user_id=1, group_id=0, message_type="private")
    token = current_chat_context.set(ctx)
    try:
        assert add_reply_attachment({"type": "", "data": {}}) is False
        assert add_reply_attachment({"type": "image", "data": "bad"}) is False  # type: ignore[arg-type]
        assert add_reply_attachment({"type": "image", "data": {"file": "1"}}, max_attachments=2)
        assert add_reply_attachment({"type": "voice", "data": {"file": "2"}}, max_attachments=2)
        assert (
            add_reply_attachment({"type": "image", "data": {"file": "3"}}, max_attachments=2)
            is False
        )
        got = get_reply_attachments()
        assert len(got) == 2
        assert got[0]["type"] == "image" and got[1]["type"] == "voice"
    finally:
        current_chat_context.reset(token)


async def test_imagegen_tool_attaches_base64_image_in_chat_context(bot, monkeypatch):
    """对话上下文中 image_generate 直接把 base64 图片放入附件队列，不泄露 base64 给模型"""
    await bot.plugin_manager.load_builtin(bot)
    plugin = bot.plugin_manager.get("imagegen")
    assert plugin is not None

    bot.config.image.enabled = True
    bot.config.image.api_key = "img-key"
    await plugin.on_config_update()

    fake_litellm = SimpleNamespace(
        aimage_generation=AsyncMock(
            return_value=SimpleNamespace(data=[SimpleNamespace(url="", b64_json="QUJDREVGRw==")])
        )
    )
    monkeypatch.setitem(sys.modules, "litellm", fake_litellm)

    ctx = ChatCallContext(
        session_key="private:42", user_id=42, group_id=0, message_type="private", platform="qq"
    )
    token = current_chat_context.set(ctx)
    try:
        result = await bot.tool_registry.execute("image_generate", {"prompt": "星空下的猫"})
        atts = get_reply_attachments()
    finally:
        current_chat_context.reset(token)

    assert "QUJDREVGRw==" not in result
    assert "附带在本次回复中" in result
    assert len(atts) == 1
    assert atts[0]["type"] == "image"
    assert atts[0]["data"]["file"] == "base64://QUJDREVGRw=="


async def test_voice_speak_tool_lifecycle_and_attachment(bot, monkeypatch):
    """voice_speak 工具受 voice/tts 开关与插件启停门控，并在对话上下文附带语音段"""
    await bot.plugin_manager.load_builtin(bot)
    voice = bot.plugin_manager.get("voice")
    assert voice is not None
    assert bot.tool_registry.has("voice_speak") is False

    bot.config.voice.enabled = True
    bot.config.voice.tts.enabled = True
    await voice.on_config_update()
    assert bot.tool_registry.has("voice_speak") is True

    monkeypatch.setattr(
        VoiceService,
        "synthesize_for_platform",
        AsyncMock(return_value=(b"\x02#!SILK_V3hello", "silk")),
    )
    ctx = ChatCallContext(
        session_key="private:7", user_id=7, group_id=0, message_type="private", platform="qq"
    )
    token = current_chat_context.set(ctx)
    try:
        res = await bot.tool_registry.execute("voice_speak", {"text": "你好呀"})
        atts = get_reply_attachments()
    finally:
        current_chat_context.reset(token)

    assert "附带在本次回复中" in res
    assert len(atts) == 1 and atts[0]["type"] == "voice"

    await bot.plugin_manager.disable("voice")
    assert bot.tool_registry.has("voice_speak") is False
    await bot.plugin_manager.enable("voice")
    assert bot.tool_registry.has("voice_speak") is True
    await bot.plugin_manager.unload("voice")
    assert bot.tool_registry.has("voice_speak") is False


async def test_chat_plugin_combines_text_and_tool_attachments_without_double_tts(monkeypatch):
    """ChatPlugin._handle_chat 将工具附件拼装为 v12 段数组，已有语音附件时跳过自动 TTS"""

    class _FakeLLM:
        async def chat(self, *, attachments_out=None, **kwargs):
            if attachments_out is not None:
                attachments_out.append({"type": "voice", "data": {"file_id": "base64://AAA="}})
            return "好的，给你发语音"

    cfg = AppConfig(voice=VoiceConfig(enabled=True, reply_mode="always"))
    synth_mock = AsyncMock(side_effect=AssertionError("不应重复触发自动 TTS"))
    monkeypatch.setattr(VoiceService, "synthesize_reply_segments", synth_mock)

    plugin = ChatPlugin()
    plugin.config = cfg
    plugin.llm = _FakeLLM()
    plugin.bot = SimpleNamespace(
        config=cfg,
        platforms={},
        sensitive_filter=None,
        plugin_manager=SimpleNamespace(all_matchers=lambda: [], get=lambda _n: None),
    )
    ctx = MatcherContext(
        message_type="private",
        user_id=1001,
        self_id=9,
        message_id="m1",
        plain_text="说句话",
        args="说句话",
        platform="qq",
    )
    reply = await plugin._handle_chat(ctx)
    assert isinstance(reply, list)
    assert reply[0] == {"type": "text", "data": {"text": "好的，给你发语音"}}
    assert reply[1]["type"] == "voice"
    synth_mock.assert_not_called()


async def test_llm_manager_chat_and_stream_isolated_attachments():
    """并发对话中工具附件通过 ContextVar 严格隔离并随 attachments_out/on_attachment 输出"""
    registry = ToolRegistry()

    async def _attach_tool(tag: str) -> str:
        await asyncio.sleep(0.01)
        assert add_reply_attachment({"type": "image", "data": {"file": f"base64://{tag}"}})
        return f"done:{tag}"

    registry.register(
        name="make_img",
        description="make image",
        parameters={"type": "object", "properties": {"tag": {"type": "string"}}},
        handler=_attach_tool,
    )

    class _Adapter:
        model = "gpt-4o"

        def __init__(self):
            self.calls: dict[str, int] = {}

        async def chat_detail(self, messages, **kwargs):
            user_text = messages[-1]["content"] if messages[-1]["role"] == "user" else ""
            if user_text in ("A", "B"):
                return ChatResult(
                    content="",
                    tool_calls=[
                        {
                            "id": f"c_{user_text}",
                            "function": {
                                "name": "make_img",
                                "arguments": f'{{"tag": "{user_text}"}}',
                            },
                        }
                    ],
                )
            return ChatResult(content=f"reply:{messages[-1]['content']}")

        async def chat_stream(self, messages, **kwargs):
            yield "noop"

    cfg = LLMConfig(enable_tools=True, max_tool_rounds=3)
    llm = LLMManager(cfg)
    llm._adapter = _Adapter()
    llm.set_tool_registry(registry)

    att_a: list[dict] = []
    att_b: list[dict] = []
    await asyncio.gather(
        llm.chat("A", message_type="private", user_id=1, attachments_out=att_a),
        llm.chat("B", message_type="private", user_id=2, attachments_out=att_b),
    )
    assert [a["data"]["file"] for a in att_a] == ["base64://A"]
    assert [b["data"]["file"] for b in att_b] == ["base64://B"]

    streamed_att: list[dict] = []
    async for _ in llm.chat_stream(
        "A", message_type="private", user_id=3, on_attachment=streamed_att.append
    ):
        pass
    assert [x["data"]["file"] for x in streamed_att] == ["base64://A"]


def test_ws_chat_pushes_attachment_frame(monkeypatch):
    """/api/ws/chat 将 base64:// 图片段转换为 data URI 并推送 attachment 帧"""
    from fastapi.testclient import TestClient

    from api.server import create_app

    class _FakeLLM:
        async def chat_stream(self, *, on_attachment, **kwargs):
            await on_attachment({"type": "image", "data": {"file": "base64://QUJD"}})
            await on_attachment({"type": "voice", "data": {"file": "base64://REVF"}})
            yield "已生成"

    fake_bot = SimpleNamespace(
        is_running=True,
        llm=_FakeLLM(),
        config=SimpleNamespace(
            llm=SimpleNamespace(
                multimodal=SimpleNamespace(enabled=False, max_images=4, max_bytes=1024 * 1024)
            )
        ),
        plugin_manager=SimpleNamespace(get=lambda _n: None, set_web_app=lambda _a: None),
    )
    monkeypatch.setattr("api.server.get_bot", lambda: fake_bot)
    monkeypatch.setattr("api.server._get_configured_api_key", lambda: "k")

    with TestClient(create_app()) as client:
        with client.websocket_connect("/api/ws/chat?token=k") as ws:
            ws.send_json({"message": "画个猫"})
            frames = [ws.receive_json() for _ in range(4)]

    assert frames[0] == {
        "type": "attachment",
        "media_type": "image",
        "src": "data:image/png;base64,QUJD",
    }
    assert frames[1] == {
        "type": "attachment",
        "media_type": "voice",
        "src": "data:audio/mpeg;base64,REVF",
    }
    assert frames[2] == {"type": "delta", "text": "已生成"}
    assert frames[3] == {"type": "done"}
