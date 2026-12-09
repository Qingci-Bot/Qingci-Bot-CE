# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""文字转语音（TTS）多后端实现

支持四种引擎：
- edge: 微软 Edge-TTS（免费免 Key，需安装 edge-tts）
- openai: OpenAI 兼容 /v1/audio/speech（兼容 OpenAI、硅基流动 CosyVoice、OneAPI 等）
- gpt_sovits: 自部署 GPT-SoVITS v2/v3 HTTP API
- fish_audio: Fish Audio /v1/tts 接口（支持参考音色 reference_id）
"""

from __future__ import annotations

import logging
import re

import httpx

from ..config import TTSConfig

logger = logging.getLogger("qingci-bot.audio.tts")

_DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
_DEFAULT_FISH_BASE = "https://api.fish.audio"

# 常用微软 Edge-TTS 中文音色（/tts list 与 Web UI 快捷选项共用）
EDGE_VOICES: tuple[tuple[str, str], ...] = (
    ("zh-CN-XiaoxiaoNeural", "晓晓（女·温暖自然）"),
    ("zh-CN-XiaoyiNeural", "晓伊（女·活泼亲切）"),
    ("zh-CN-YunxiNeural", "云希（男·阳光少年）"),
    ("zh-CN-YunjianNeural", "云健（男·沉稳解说）"),
    ("zh-CN-YunyangNeural", "云扬（男·新闻播报）"),
    ("zh-CN-liaoning-XiaobeiNeural", "晓北（女·东北方言）"),
    ("zh-CN-shaanxi-XiaoniNeural", "晓妮（女·陕西方言）"),
    ("zh-TW-HsiaoChenNeural", "晓臻（女·台湾国语）"),
    ("zh-HK-HiuMaanNeural", "晓曼（女·粤语）"),
)

# 清理 Markdown / URL / 代码块以改善朗读自然度
_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_MD_SYMBOL_RE = re.compile(r"[*_~#>]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


class TTSError(RuntimeError):
    """文字转语音失败"""


def clean_text_for_tts(text: str) -> str:
    """将含 Markdown / 代码块 / URL 的回复清洗为适合朗读的纯文本"""
    s = _CODE_BLOCK_RE.sub("，代码内容请查看文字。", text)
    s = _MD_LINK_RE.sub(r"\1", s)
    s = _INLINE_CODE_RE.sub(r"\1", s)
    s = _URL_RE.sub("", s)
    s = _MD_SYMBOL_RE.sub("", s)
    s = _MULTI_SPACE_RE.sub(" ", s).strip()
    return s


def _build_endpoint(api_url: str, suffix: str, default_base: str) -> str:
    base = (api_url or "").strip().rstrip("/")
    if not base:
        base = default_base
    if base.endswith(suffix):
        return base
    return f"{base}{suffix}"


async def _synthesize_edge(text: str, cfg: TTSConfig, *, voice_override: str) -> tuple[bytes, str]:
    try:
        import edge_tts  # type: ignore[import-not-found]
    except ImportError as e:
        raise TTSError(
            "Edge-TTS 需要安装可选依赖 edge-tts（`pip install 'qingci-bot-ce[voice]'` 或 `pip install edge-tts`）"
        ) from e

    voice = (voice_override or cfg.voice or "zh-CN-XiaoxiaoNeural").strip()
    communicate = edge_tts.Communicate(
        text,
        voice=voice,
        rate=cfg.rate or "+0%",
        pitch=cfg.pitch or "+0Hz",
    )
    chunks: list[bytes] = []
    try:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                chunks.append(chunk["data"])
    except Exception as e:
        raise TTSError(f"Edge-TTS 合成失败: {e}") from e

    audio = b"".join(chunks)
    if not audio:
        raise TTSError("Edge-TTS 未返回音频数据")
    return audio, "mp3"


async def _synthesize_openai(
    text: str,
    cfg: TTSConfig,
    *,
    voice_override: str,
    fallback_api_key: str,
    fallback_api_url: str,
) -> tuple[bytes, str]:
    api_key = (cfg.api_key or "").strip() or (fallback_api_key or "").strip()
    if not api_key:
        raise TTSError("OpenAI 兼容 TTS 未配置 api_key（且无可回退的 llm.api_key）")

    endpoint = _build_endpoint(
        cfg.api_url or fallback_api_url,
        "/audio/speech",
        _DEFAULT_OPENAI_BASE,
    )
    voice = (voice_override or cfg.voice or "alloy").strip()
    payload = {
        "model": cfg.model or "tts-1",
        "input": text,
        "voice": voice,
        "response_format": "mp3",
        "speed": max(0.25, min(4.0, float(cfg.speed or 1.0))),
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=cfg.timeout) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
    except httpx.HTTPError as e:
        raise TTSError(f"OpenAI 兼容 TTS 请求失败: {e}") from e

    if resp.status_code >= 400:
        raise TTSError(f"TTS 接口返回 HTTP {resp.status_code}: {resp.text[:300].strip()}")
    if not resp.content:
        raise TTSError("TTS 接口返回空音频")
    return resp.content, "mp3"


async def _synthesize_gpt_sovits(text: str, cfg: TTSConfig) -> tuple[bytes, str]:
    base = (cfg.api_url or "").strip().rstrip("/")
    if not base:
        raise TTSError("GPT-SoVITS 模式需配置 voice.tts.api_url（如 http://127.0.0.1:9880）")
    endpoint = base if base.endswith("/tts") else f"{base}/tts"

    payload: dict[str, object] = {
        "text": text,
        "text_lang": cfg.text_lang or "zh",
        "ref_audio_path": cfg.ref_audio_path,
        "prompt_text": cfg.prompt_text,
        "prompt_lang": cfg.prompt_lang or "zh",
        "speed_factor": max(0.5, min(2.0, float(cfg.speed or 1.0))),
        "media_type": "wav",
    }
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key.strip()}"

    try:
        async with httpx.AsyncClient(timeout=cfg.timeout) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
    except httpx.HTTPError as e:
        raise TTSError(f"GPT-SoVITS 请求失败: {e}") from e

    if resp.status_code >= 400:
        raise TTSError(f"GPT-SoVITS 返回 HTTP {resp.status_code}: {resp.text[:300].strip()}")
    if not resp.content:
        raise TTSError("GPT-SoVITS 返回空音频")
    return resp.content, "wav"


async def _synthesize_fish_audio(
    text: str,
    cfg: TTSConfig,
    *,
    voice_override: str,
) -> tuple[bytes, str]:
    api_key = (cfg.api_key or "").strip()
    if not api_key:
        raise TTSError("Fish Audio 模式需配置 voice.tts.api_key")

    endpoint = _build_endpoint(cfg.api_url, "/v1/tts", _DEFAULT_FISH_BASE)
    payload: dict[str, object] = {
        "text": text,
        "format": "mp3",
    }
    ref_id = (voice_override or cfg.reference_id or "").strip()
    if ref_id:
        payload["reference_id"] = ref_id

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=cfg.timeout) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
    except httpx.HTTPError as e:
        raise TTSError(f"Fish Audio 请求失败: {e}") from e

    if resp.status_code >= 400:
        raise TTSError(f"Fish Audio 返回 HTTP {resp.status_code}: {resp.text[:300].strip()}")
    if not resp.content:
        raise TTSError("Fish Audio 返回空音频")
    return resp.content, "mp3"


async def synthesize_speech(
    text: str,
    cfg: TTSConfig,
    *,
    voice_override: str = "",
    fallback_api_key: str = "",
    fallback_api_url: str = "",
) -> tuple[bytes, str]:
    """统一 TTS 入口：返回 (audio_bytes, fmt)"""
    content = (text or "").strip()
    if not content:
        raise TTSError("合成文本为空")

    provider = (cfg.provider or "edge").lower()
    if provider == "edge":
        return await _synthesize_edge(content, cfg, voice_override=voice_override)
    if provider == "openai":
        return await _synthesize_openai(
            content,
            cfg,
            voice_override=voice_override,
            fallback_api_key=fallback_api_key,
            fallback_api_url=fallback_api_url,
        )
    if provider == "gpt_sovits":
        return await _synthesize_gpt_sovits(content, cfg)
    if provider == "fish_audio":
        return await _synthesize_fish_audio(content, cfg, voice_override=voice_override)
    raise TTSError(f"不支持的 TTS 引擎: {cfg.provider}")
