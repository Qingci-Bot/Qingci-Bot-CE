# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""语音转文字（STT / ASR）多后端实现

支持三种引擎：
- openai: OpenAI 兼容 /v1/audio/transcriptions（兼容 OpenAI Whisper、Groq Whisper、
  硅基流动 FunAudioLLM/SenseVoiceSmall、OneAPI 等）
- sherpa_onnx: 本地离线 ONNX 识别（需安装 sherpa-onnx 并配置 model_dir）
- custom: 自定义 HTTP multipart 接口（如自建 FunASR / whisper.cpp server）
"""

from __future__ import annotations

import asyncio
import io
import logging
import wave
from pathlib import Path
from typing import Any

import httpx

from ..config import STTConfig
from .transcode import audio_to_wav, detect_audio_format

logger = logging.getLogger("qingci-bot.audio.stt")

_DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"

# 主流 OpenAI 兼容 STT 接口直接支持的音频封装；SILK / AMR 需先转 WAV
_OPENAI_NATIVE_FORMATS = {"wav", "mp3", "ogg", "flac", "m4a", "webm", "mp4", "mpeg"}

_MIME_BY_EXT = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "webm": "audio/webm",
}


class STTError(RuntimeError):
    """语音转文字失败"""


def _build_endpoint(api_url: str, suffix: str, default_base: str) -> str:
    """规范化 OpenAI 兼容端点：允许用户只填基址（带或不带 /v1）或完整路径"""
    base = (api_url or "").strip().rstrip("/")
    if not base:
        base = default_base
    if base.endswith(suffix):
        return base
    return f"{base}{suffix}"


async def _transcribe_openai(
    data: bytes,
    cfg: STTConfig,
    *,
    source_fmt: str,
    fallback_api_key: str,
    fallback_api_url: str,
) -> str:
    api_key = (cfg.api_key or "").strip() or (fallback_api_key or "").strip()
    if not api_key:
        raise STTError("STT 未配置 api_key（且无可回退的 llm.api_key）")

    fmt = detect_audio_format(data, fallback=source_fmt or "wav")
    if fmt not in _OPENAI_NATIVE_FORMATS:
        data = await audio_to_wav(data, source_fmt=fmt, sample_rate=16000)
        fmt = "wav"

    endpoint = _build_endpoint(
        cfg.api_url or fallback_api_url,
        "/audio/transcriptions",
        _DEFAULT_OPENAI_BASE,
    )
    mime = _MIME_BY_EXT.get(fmt, "application/octet-stream")
    form_data: dict[str, str] = {"model": cfg.model or "whisper-1"}
    if cfg.language:
        form_data["language"] = cfg.language

    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        async with httpx.AsyncClient(timeout=cfg.timeout) as client:
            resp = await client.post(
                endpoint,
                headers=headers,
                data=form_data,
                files={"file": (f"voice.{fmt}", data, mime)},
            )
    except httpx.HTTPError as e:
        raise STTError(f"STT 请求失败: {e}") from e

    if resp.status_code >= 400:
        detail = resp.text[:300].strip()
        raise STTError(f"STT 接口返回 HTTP {resp.status_code}: {detail}")

    ctype = resp.headers.get("content-type", "")
    if "application/json" in ctype:
        payload = resp.json()
        text = str(payload.get("text") or "").strip()
    else:
        text = resp.text.strip()
    return text


def _sherpa_recognize_sync(wav_bytes: bytes, model_dir: str, language: str) -> str:
    """在工作线程中调用 sherpa-onnx 离线识别（自动探测 SenseVoice / Paraformer）"""
    try:
        import sherpa_onnx  # type: ignore[import-not-found]
    except ImportError as e:
        raise STTError("本地离线识别需要安装 sherpa-onnx（`pip install sherpa-onnx`）") from e

    root = Path(model_dir).expanduser()
    if not root.is_dir():
        raise STTError(f"sherpa_onnx 模型目录不存在: {root}")

    tokens = root / "tokens.txt"
    if not tokens.is_file():
        raise STTError(f"sherpa_onnx 模型目录缺少 tokens.txt: {root}")

    # 优先识别 SenseVoice（model.int8.onnx 或 model.onnx）
    model_file = root / "model.int8.onnx"
    if not model_file.is_file():
        model_file = root / "model.onnx"
    if not model_file.is_file():
        raise STTError(f"sherpa_onnx 模型目录缺少 model.onnx / model.int8.onnx: {root}")

    recognizer: Any
    if hasattr(sherpa_onnx.OfflineRecognizer, "from_sense_voice"):
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model_file),
            tokens=str(tokens),
            language=language or "auto",
            use_itn=True,
        )
    else:
        recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=str(model_file),
            tokens=str(tokens),
        )

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sample_rate = wf.getframerate()
        raw_frames = wf.readframes(wf.getnframes())

    # 16-bit signed PCM → [-1.0, 1.0] float32 列表
    import array

    samples_i16 = array.array("h")
    samples_i16.frombytes(raw_frames)
    samples = [s / 32768.0 for s in samples_i16]

    stream = recognizer.create_stream()
    stream.accept_waveform(sample_rate, samples)
    recognizer.decode_stream(stream)
    return str(getattr(stream.result, "text", "") or "").strip()


async def _transcribe_sherpa_onnx(data: bytes, cfg: STTConfig, *, source_fmt: str) -> str:
    if not cfg.model_dir:
        raise STTError("sherpa_onnx 模式需配置 voice.stt.model_dir（本地模型目录）")
    wav_bytes = await audio_to_wav(data, source_fmt=source_fmt, sample_rate=16000)
    return await asyncio.to_thread(_sherpa_recognize_sync, wav_bytes, cfg.model_dir, cfg.language)


async def _transcribe_custom(data: bytes, cfg: STTConfig, *, source_fmt: str) -> str:
    url = (cfg.api_url or "").strip()
    if not url:
        raise STTError("custom STT 模式需配置 voice.stt.api_url")

    fmt = detect_audio_format(data, fallback=source_fmt or "wav")
    if fmt == "silk":
        data = await audio_to_wav(data, source_fmt=fmt, sample_rate=16000)
        fmt = "wav"

    headers: dict[str, str] = {}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key.strip()}"

    mime = _MIME_BY_EXT.get(fmt, "application/octet-stream")
    form_data: dict[str, str] = {}
    if cfg.language:
        form_data["language"] = cfg.language
    if cfg.model:
        form_data["model"] = cfg.model

    try:
        async with httpx.AsyncClient(timeout=cfg.timeout) as client:
            resp = await client.post(
                url,
                headers=headers,
                data=form_data,
                files={"file": (f"voice.{fmt}", data, mime)},
            )
    except httpx.HTTPError as e:
        raise STTError(f"自定义 STT 请求失败: {e}") from e

    if resp.status_code >= 400:
        raise STTError(f"自定义 STT 返回 HTTP {resp.status_code}: {resp.text[:300].strip()}")

    if "application/json" in resp.headers.get("content-type", ""):
        payload = resp.json()
        field = (cfg.text_field or "text").strip()
        val: Any = payload
        for part in field.split("."):
            if isinstance(val, dict):
                val = val.get(part)
            else:
                val = None
                break
        return str(val or "").strip()
    return resp.text.strip()


async def transcribe_audio(
    data: bytes,
    cfg: STTConfig,
    *,
    source_fmt: str = "",
    fallback_api_key: str = "",
    fallback_api_url: str = "",
) -> str:
    """统一 STT 入口：根据 cfg.provider 分派至对应后端"""
    if not data:
        raise STTError("音频数据为空")

    provider = (cfg.provider or "openai").lower()
    if provider == "openai":
        return await _transcribe_openai(
            data,
            cfg,
            source_fmt=source_fmt,
            fallback_api_key=fallback_api_key,
            fallback_api_url=fallback_api_url,
        )
    if provider == "sherpa_onnx":
        return await _transcribe_sherpa_onnx(data, cfg, source_fmt=source_fmt)
    if provider == "custom":
        return await _transcribe_custom(data, cfg, source_fmt=source_fmt)
    raise STTError(f"不支持的 STT 引擎: {cfg.provider}")
