# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""语音收发（STT / TTS / 跨平台转码 / 内置 voice 插件 / chat 闭环）测试"""

from __future__ import annotations

import base64
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from bot.audio import (
    AudioTranscodeError,
    STTError,
    TTSError,
    VoiceService,
    build_voice_segment,
    clean_text_for_tts,
    detect_audio_format,
    download_voice,
    extract_voice_segments,
    has_voice_segment,
    synthesize_speech,
    transcode_for_platform,
    transcribe_audio,
)
from bot.config import AppConfig, STTConfig, TTSConfig, VoiceConfig
from bot.plugin.builtin.chat import ChatPlugin, chat_trigger
from bot.plugin.builtin.voice import VoicePlugin
from bot.plugin.protocol.matcher import MatcherContext


class _MockAsyncClient:
    """拦截 httpx.AsyncClient 的轻量替身，避免发真实网络请求"""

    def __init__(self, *, post_resp=None, stream_chunks: list[bytes] | None = None):
        self.post_resp = post_resp
        self.stream_chunks = stream_chunks or []
        self.last_post: dict = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        self.last_post = {"url": url, **kwargs}
        return self.post_resp

    def stream(self, method, url, **kwargs):
        chunks = self.stream_chunks

        class _StreamCtx:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self):
                return None

            async def aiter_bytes(self):
                for c in chunks:
                    yield c

        return _StreamCtx()


# ============ 格式探测与转码 ============


def test_detect_audio_format_magic_bytes():
    assert detect_audio_format(b"\x02#!SILK_V3xxxx") == "silk"
    assert detect_audio_format(b"#!SILK_V3xxxx") == "silk"
    assert detect_audio_format(b"RIFF\x24\x00\x00\x00WAVEfmt ") == "wav"
    assert detect_audio_format(b"OggS\x00\x02") == "ogg"
    assert detect_audio_format(b"fLaC\x00\x00") == "flac"
    assert detect_audio_format(b"#!AMR\n") == "amr"
    assert detect_audio_format(b"ID3\x03\x00") == "mp3"
    assert detect_audio_format(b"\xff\xfb\x90\x00") == "mp3"
    assert detect_audio_format(b"\x00\x00\x00\x18ftypM4A ") == "m4a"
    assert detect_audio_format(b"unknown", fallback=".MP3") == "mp3"


def test_clean_text_for_tts_strips_markdown_and_urls():
    raw = "## 标题\n请看 **重点** 和 [文档](https://example.com) https://a.b/c\n```python\nprint(1)\n```"
    cleaned = clean_text_for_tts(raw)
    assert "```" not in cleaned
    assert "https://" not in cleaned
    assert "重点" in cleaned
    assert "文档" in cleaned
    assert "代码内容请查看文字" in cleaned


@pytest.mark.asyncio
async def test_transcode_for_platform_routes_correctly(monkeypatch):
    mp3 = b"ID3\x03\x00fake-mp3"
    monkeypatch.setattr(
        "bot.audio.transcode.audio_to_silk", AsyncMock(return_value=b"\x02#!SILK_V3ok")
    )
    monkeypatch.setattr("bot.audio.transcode.audio_to_ogg_opus", AsyncMock(return_value=b"OggS-ok"))

    qq_bytes, qq_ext = await transcode_for_platform(mp3, "mp3", "qq")
    assert qq_ext == "silk" and qq_bytes.startswith(b"\x02#!SILK_V3")

    tg_bytes, tg_ext = await transcode_for_platform(mp3, "mp3", "telegram")
    assert tg_ext == "ogg" and tg_bytes == b"OggS-ok"

    ob_bytes, ob_ext = await transcode_for_platform(mp3, "mp3", "onebot", onebot_silk=False)
    assert ob_ext == "mp3" and ob_bytes == mp3

    ob_silk, ob_silk_ext = await transcode_for_platform(mp3, "mp3", "onebot", onebot_silk=True)
    assert ob_silk_ext == "silk" and ob_silk.startswith(b"\x02#!SILK_V3")


@pytest.mark.asyncio
async def test_transcode_telegram_falls_back_when_transcoder_missing(monkeypatch):
    mp3 = b"ID3\x03\x00fake-mp3"
    monkeypatch.setattr(
        "bot.audio.transcode.audio_to_ogg_opus",
        AsyncMock(side_effect=AudioTranscodeError("no ffmpeg")),
    )
    out, ext = await transcode_for_platform(mp3, "mp3", "telegram")
    assert out == mp3 and ext == "mp3"


# ============ STT 多引擎 ============


@pytest.mark.asyncio
async def test_stt_openai_uses_fallback_key_and_parses_json(monkeypatch):
    resp = MagicMock(status_code=200, headers={"content-type": "application/json"})
    resp.json.return_value = {"text": " 你好大肥鱼 "}
    client = _MockAsyncClient(post_resp=resp)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client)

    cfg = STTConfig(provider="openai", model="FunAudioLLM/SenseVoiceSmall", language="zh")
    text = await transcribe_audio(
        b"RIFF\x24\x00\x00\x00WAVEfmt ",
        cfg,
        fallback_api_key="sk-llm-key",
        fallback_api_url="https://api.siliconflow.cn/v1",
    )
    assert text == "你好大肥鱼"
    assert client.last_post["url"] == "https://api.siliconflow.cn/v1/audio/transcriptions"
    assert client.last_post["headers"]["Authorization"] == "Bearer sk-llm-key"
    assert client.last_post["data"]["model"] == "FunAudioLLM/SenseVoiceSmall"


@pytest.mark.asyncio
async def test_stt_openai_requires_key():
    with pytest.raises(STTError, match="api_key"):
        await transcribe_audio(b"RIFF\x24\x00\x00\x00WAVE", STTConfig(provider="openai"))


@pytest.mark.asyncio
async def test_stt_custom_nested_json_field(monkeypatch):
    resp = MagicMock(status_code=200, headers={"content-type": "application/json"})
    resp.json.return_value = {"data": {"transcript": "自定义识别结果"}}
    client = _MockAsyncClient(post_resp=resp)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client)

    cfg = STTConfig(
        provider="custom",
        api_url="http://127.0.0.1:8080/asr",
        text_field="data.transcript",
    )
    text = await transcribe_audio(b"RIFF\x24\x00\x00\x00WAVE", cfg)
    assert text == "自定义识别结果"


@pytest.mark.asyncio
async def test_stt_sherpa_requires_model_dir():
    with pytest.raises(STTError, match="model_dir"):
        await transcribe_audio(b"RIFF\x24\x00\x00\x00WAVE", STTConfig(provider="sherpa_onnx"))


# ============ TTS 多引擎 ============


@pytest.mark.asyncio
async def test_tts_edge_streams_audio(monkeypatch):
    class _FakeCommunicate:
        def __init__(self, text, voice, rate, pitch):
            self.text = text
            self.voice = voice

        async def stream(self):
            yield {"type": "audio", "data": b"ID3\x03"}
            yield {"type": "WordBoundary", "data": b""}
            yield {"type": "audio", "data": b"audio-body"}

    monkeypatch.setitem(sys.modules, "edge_tts", SimpleNamespace(Communicate=_FakeCommunicate))
    audio, fmt = await synthesize_speech("你好世界", TTSConfig(provider="edge"))
    assert fmt == "mp3"
    assert audio == b"ID3\x03audio-body"


@pytest.mark.asyncio
async def test_tts_openai_gpt_sovits_and_fish_audio(monkeypatch):
    resp = MagicMock(status_code=200, content=b"ID3\x03speech", text="")
    client = _MockAsyncClient(post_resp=resp)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client)

    audio, fmt = await synthesize_speech(
        "测试",
        TTSConfig(provider="openai", model="tts-1", voice="nova"),
        fallback_api_key="sk-test",
    )
    assert fmt == "mp3" and audio == b"ID3\x03speech"
    assert client.last_post["url"].endswith("/audio/speech")

    audio2, fmt2 = await synthesize_speech(
        "测试",
        TTSConfig(
            provider="gpt_sovits",
            api_url="http://127.0.0.1:9880",
            ref_audio_path="/tmp/ref.wav",
            prompt_text="参考文本",
        ),
    )
    assert fmt2 == "wav" and audio2 == b"ID3\x03speech"
    assert client.last_post["url"] == "http://127.0.0.1:9880/tts"

    audio3, fmt3 = await synthesize_speech(
        "测试",
        TTSConfig(provider="fish_audio", api_key="fish-key", reference_id="ref-123"),
    )
    assert fmt3 == "mp3" and audio3 == b"ID3\x03speech"
    assert client.last_post["json"]["reference_id"] == "ref-123"


@pytest.mark.asyncio
async def test_tts_empty_text_raises():
    with pytest.raises(TTSError, match="为空"):
        await synthesize_speech("   ", TTSConfig(provider="edge"))


# ============ 语音下载与消息段提取 ============


@pytest.mark.asyncio
async def test_download_voice_qq_prefers_wav_url(monkeypatch):
    downloaded_urls: list[str] = []

    class _TrackingClient(_MockAsyncClient):
        def stream(self, method, url, **kwargs):
            downloaded_urls.append(url)
            return super().stream(method, url, **kwargs)

    client = _TrackingClient(stream_chunks=[b"RIFF\x24\x00\x00\x00WAVEdata"])
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client)

    data, fmt = await download_voice(
        None,
        {"url": "https://qq.example/raw.silk", "wav_url": "https://qq.example/converted.wav"},
        platform="qq",
    )
    assert downloaded_urls == ["https://qq.example/converted.wav"]
    assert fmt == "wav" and data.startswith(b"RIFF")


@pytest.mark.asyncio
async def test_download_voice_telegram_calls_get_file(monkeypatch):
    conn = SimpleNamespace(
        call_api=AsyncMock(return_value={"url": "https://api.telegram.org/file/bot1/voice.oga"})
    )
    client = _MockAsyncClient(stream_chunks=[b"OggS\x00\x02opus"])
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client)

    data, fmt = await download_voice(conn, {"file_id": "AwAC123"}, platform="telegram")
    conn.call_api.assert_awaited_once()
    assert fmt == "ogg" and data.startswith(b"OggS")


@pytest.mark.asyncio
async def test_download_voice_enforces_max_bytes():
    raw = b"RIFF" + b"x" * 200
    b64 = base64.b64encode(raw).decode("ascii")
    with pytest.raises(STTError, match="上限"):
        await download_voice(None, {"file": f"base64://{b64}"}, platform="onebot", max_bytes=50)


def test_extract_voice_segments_and_build():
    ctx = SimpleNamespace(
        segments=[
            {"type": "text", "data": {"text": "hi"}},
            {"type": "voice", "data": {"url": "https://a.com/1.wav"}},
            {"type": "record", "data": {"file": "a.silk"}},
        ]
    )
    assert has_voice_segment(ctx)
    assert len(extract_voice_segments(ctx)) == 2
    segs = build_voice_segment(b"abc")
    assert segs[0]["type"] == "voice"
    assert segs[0]["data"]["file_id"].startswith("base64://")


# ============ 内置 VoicePlugin ============


@pytest.mark.asyncio
async def test_voice_plugin_cmd_tts_disabled_list_and_synthesize(monkeypatch):
    cfg = AppConfig()
    bot = SimpleNamespace(config=cfg)
    plugin = VoicePlugin()
    plugin.bot = bot
    plugin.matchers = []
    await plugin.on_load()

    ctx_empty = MatcherContext(user_id=1001, args="", platform="qq")
    assert "用法" in str(await plugin._cmd_tts(ctx_empty))

    ctx_list = MatcherContext(user_id=1001, args="音色", platform="qq")
    list_reply = str(await plugin._cmd_tts(ctx_list))
    assert "zh-CN-XiaoxiaoNeural" in list_reply

    ctx_disabled = MatcherContext(user_id=1001, args="你好", platform="qq")
    assert "未启用" in str(await plugin._cmd_tts(ctx_disabled))

    cfg.voice.enabled = True
    monkeypatch.setattr(
        VoiceService,
        "synthesize_for_platform",
        AsyncMock(return_value=(b"\x02#!SILK_V3fake", "silk")),
    )
    ctx_ok = MatcherContext(user_id=1001, args="你好呀", platform="qq")
    res = await plugin._cmd_tts(ctx_ok)
    assert isinstance(res, list)
    assert res[0]["type"] == "voice"
    assert res[0]["data"]["file_id"].startswith("base64://")


# ============ ChatPlugin 语音收发闭环 ============


@pytest.mark.asyncio
async def test_chat_plugin_voice_roundtrip_and_fallback(monkeypatch):
    cfg = AppConfig(
        voice=VoiceConfig(
            enabled=True,
            reply_mode="reply_voice",
            max_tts_chars=100,
            send_text_fallback=True,
        )
    )
    llm = SimpleNamespace(chat=AsyncMock(return_value="你好，收到你的语音啦！"))
    bot = SimpleNamespace(
        config=cfg,
        llm=llm,
        db=None,
        platforms={},
        connection=None,
        sensitive_filter=None,
        plugin_manager=SimpleNamespace(plugins={}),
    )

    plugin = ChatPlugin()
    plugin.bot = bot
    plugin.config = cfg
    plugin.llm = llm

    # 1. 纯语音私聊应通过 chat_trigger
    ctx = MatcherContext(
        message_type="private",
        user_id=1001,
        plain_text="",
        segments=[{"type": "voice", "data": {"wav_url": "https://qq.example/a.wav"}}],
        platform="qq",
    )
    rule = chat_trigger()
    assert await rule.check(bot, {}, ctx) is True

    # 2. STT 转写 + LLM 回复 + reply_voice 返回语音段
    monkeypatch.setattr(VoiceService, "transcribe_context", AsyncMock(return_value="今天天气真好"))
    monkeypatch.setattr(
        VoiceService,
        "synthesize_for_platform",
        AsyncMock(return_value=(b"\x02#!SILK_V3reply", "silk")),
    )
    reply = await plugin._handle_chat(ctx)
    assert isinstance(reply, list)
    assert reply[0]["type"] == "voice"
    llm.chat.assert_awaited_once()
    assert llm.chat.await_args.kwargs["message"] == "今天天气真好"

    # 3. 合成失败时自动回退纯文本
    monkeypatch.setattr(
        VoiceService,
        "synthesize_for_platform",
        AsyncMock(side_effect=TTSError("network down")),
    )
    fallback_reply = await plugin._handle_chat(ctx)
    assert fallback_reply == "你好，收到你的语音啦！"

    # 4. 超出 max_tts_chars 时自动回退纯文本
    cfg.voice.max_tts_chars = 5
    long_reply = await plugin._handle_chat(ctx)
    assert long_reply == "你好，收到你的语音啦！"


@pytest.mark.asyncio
async def test_voice_plugin_disable_stops_chat_voice_and_publishes_event(bot, monkeypatch):
    """禁用 voice 插件时同步停用 chat 语音收发，启用时导出服务并发布 voice.synthesized"""
    await bot.plugin_manager.load_builtin(bot)
    voice_plugin = bot.plugin_manager.get("voice")
    chat_plugin = bot.plugin_manager.get("chat")
    assert voice_plugin is not None and chat_plugin is not None

    bot.config.voice.enabled = True
    bot.config.voice.tts.enabled = True

    events: list[tuple[str, dict]] = []

    async def _on_synth(evt: str, data: dict) -> None:
        events.append((evt, data))

    await bot.event_bus.subscribe("voice.synthesized", _on_synth)

    monkeypatch.setattr(
        VoiceService,
        "synthesize_for_platform",
        AsyncMock(return_value=(b"\x02#!SILK_V3fake", "silk")),
    )
    exports = voice_plugin.get_exports("voice")
    assert exports is not None
    audio_bytes, fmt = await exports["synthesize"]("你好", "qq")
    assert fmt == "silk" and len(audio_bytes) > 0
    assert events and events[-1][0] == "voice.synthesized"

    # 禁用 voice 插件后，chat_trigger 不再接管纯语音消息
    await bot.plugin_manager.disable("voice")
    ctx_voice_only = MatcherContext(
        message_type="private",
        user_id=1001,
        plain_text="",
        segments=[{"type": "voice", "data": {"wav_url": "https://qq.example/a.wav"}}],
        platform="qq",
    )
    assert await chat_trigger().check(bot, {}, ctx_voice_only) is False
