# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""跨平台音频格式探测与转码

不同即时通讯平台对语音格式有各自硬性要求：
- QQ 官方机器人：发送语音（file_type=3）要求 SILK v3 格式；接收端平台已提供 wav_url
- Telegram：sendVoice 要求 OGG/Opus，否则客户端退化为普通音频文件
- OneBot 11 / 12：主流协议端（NapCat / LLBot / Lagrange）原生支持 MP3/WAV，
  也支持可选转为 SILK

转码策略：
- 优先使用 PyAV（`av`，轮子内置 FFmpeg 动态库，无需系统预装 ffmpeg）+ `pilk`（SILK 编解码）
- 其次回退系统 PATH 中的 `ffmpeg` 可执行文件
- 均缺失时抛出带安装指引的 AudioTranscodeError，由上层决定是否回退纯文本
"""

from __future__ import annotations

import asyncio
import io
import logging
import shutil
import tempfile
import wave
from pathlib import Path

logger = logging.getLogger("qingci-bot.audio.transcode")

# Tencent SILK v3 魔数（标准 SILK 头为 #!SILK_V3，QQ 封装常带前缀字节 0x02）
_SILK_MAGIC = b"#!SILK_V3"
_QQ_SILK_MAGIC = b"\x02#!SILK_V3"


class AudioTranscodeError(RuntimeError):
    """音频格式转码失败（缺少依赖或音频损坏）"""


def detect_audio_format(data: bytes, fallback: str = "") -> str:
    """通过文件魔数嗅探音频格式，无法识别时返回 fallback（小写扩展名）"""
    if not data:
        return fallback.lower().lstrip(".")
    head = data[:16]
    if head.startswith(_QQ_SILK_MAGIC) or head.startswith(_SILK_MAGIC):
        return "silk"
    if head.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "wav"
    if head.startswith(b"OggS"):
        return "ogg"
    if head.startswith(b"fLaC"):
        return "flac"
    if head.startswith(b"#!AMR"):
        return "amr"
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mp3"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "m4a"
    return fallback.lower().lstrip(".")


def _pcm_to_wav_bytes(pcm: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    """将 16-bit signed little-endian PCM 封装为 WAV 字节"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def _decode_to_pcm_pyav(data: bytes, sample_rate: int = 24000) -> bytes:
    """使用 PyAV 将任意常见音频解码为单声道 16-bit PCM"""
    import av  # type: ignore[import-not-found]

    pcm_chunks: list[bytes] = []
    with av.open(io.BytesIO(data)) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                pcm_chunks.append(bytes(resampled.planes[0]))
        for resampled in resampler.resample(None):
            pcm_chunks.append(bytes(resampled.planes[0]))
    return b"".join(pcm_chunks)


def _encode_ogg_opus_pyav(data: bytes) -> bytes:
    """使用 PyAV 将音频转码为 OGG/Opus（Telegram sendVoice 标准格式）"""
    import av  # type: ignore[import-not-found]

    out = io.BytesIO()
    with av.open(io.BytesIO(data)) as in_container:
        with av.open(out, mode="w", format="ogg") as out_container:
            stream = out_container.add_stream("libopus", rate=48000)
            stream.layout = "mono"
            resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
            for frame in in_container.decode(audio=0):
                for resampled in resampler.resample(frame):
                    for packet in stream.encode(resampled):
                        out_container.mux(packet)
            for resampled in resampler.resample(None):
                for packet in stream.encode(resampled):
                    out_container.mux(packet)
            for packet in stream.encode(None):
                out_container.mux(packet)
    return out.getvalue()


async def _run_ffmpeg(data: bytes, args: list[str]) -> bytes:
    """调用系统 ffmpeg 通过 stdin/stdout 转码"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AudioTranscodeError(
            "未检测到音频转码工具：请安装可选依赖 `pip install 'qingci-bot-ce[voice]'`（含 PyAV）"
            "或在系统 PATH 中安装 ffmpeg"
        )
    proc = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "pipe:0",
        *args,
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate(input=data)
    if proc.returncode != 0 or not stdout:
        err = stderr.decode("utf-8", errors="replace").strip()
        raise AudioTranscodeError(f"ffmpeg 转码失败 (rc={proc.returncode}): {err}")
    return stdout


async def decode_to_pcm(data: bytes, sample_rate: int = 24000, source_fmt: str = "") -> bytes:
    """将输入音频解码为单声道 16-bit little-endian PCM"""
    fmt = detect_audio_format(data, fallback=source_fmt)
    if fmt == "silk":
        return await asyncio.to_thread(_silk_to_pcm_sync, data, sample_rate)

    # 优先 PyAV（纯轮子，免外部二进制）
    try:
        return await asyncio.to_thread(_decode_to_pcm_pyav, data, sample_rate)
    except ImportError:
        pass
    except Exception as e:
        logger.debug("PyAV 解码失败，尝试回退 ffmpeg: %s", e)

    return await _run_ffmpeg(
        data,
        ["-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(sample_rate)],
    )


def _silk_to_pcm_sync(data: bytes, sample_rate: int = 24000) -> bytes:
    """使用 pilk 将 SILK 解码为 16-bit PCM"""
    try:
        import pilk  # type: ignore[import-not-found]
    except ImportError as e:
        raise AudioTranscodeError(
            "缺少 SILK 解码依赖 pilk，请安装 `pip install 'qingci-bot-ce[voice]'` 或 `pip install pilk`"
        ) from e

    with tempfile.TemporaryDirectory(prefix="qingci_silk_") as tmp:
        in_path = Path(tmp) / "in.silk"
        out_path = Path(tmp) / "out.pcm"
        in_path.write_bytes(data)
        pilk.decode(str(in_path), str(out_path), pcm_rate=sample_rate)
        return out_path.read_bytes()


def _pcm_to_silk_sync(pcm: bytes, sample_rate: int = 24000) -> bytes:
    """使用 pilk 将 16-bit PCM 编码为 QQ 兼容的 SILK v3 字节"""
    try:
        import pilk  # type: ignore[import-not-found]
    except ImportError as e:
        raise AudioTranscodeError(
            "缺少 SILK 编码依赖 pilk（QQ 官方发送语音必需），请安装 `pip install 'qingci-bot-ce[voice]'`"
        ) from e

    with tempfile.TemporaryDirectory(prefix="qingci_silk_") as tmp:
        in_path = Path(tmp) / "in.pcm"
        out_path = Path(tmp) / "out.silk"
        in_path.write_bytes(pcm)
        # tencent=True 会写入 QQ 要求的 0x02 前缀并省略尾部 0xFFFF
        pilk.encode(str(in_path), str(out_path), pcm_rate=sample_rate, tencent=True)
        return out_path.read_bytes()


async def audio_to_wav(data: bytes, source_fmt: str = "", sample_rate: int = 16000) -> bytes:
    """将任意音频（含 SILK / AMR / OGG / MP3）转为标准单声道 WAV（供 STT 使用）"""
    fmt = detect_audio_format(data, fallback=source_fmt)
    if fmt == "wav" and sample_rate <= 0:
        return data
    pcm = await decode_to_pcm(data, sample_rate=sample_rate or 16000, source_fmt=fmt)
    return _pcm_to_wav_bytes(pcm, sample_rate=sample_rate or 16000, channels=1)


async def audio_to_silk(data: bytes, source_fmt: str = "") -> bytes:
    """将音频转为 QQ 兼容 SILK v3 格式"""
    fmt = detect_audio_format(data, fallback=source_fmt)
    if fmt == "silk":
        return data
    pcm = await decode_to_pcm(data, sample_rate=24000, source_fmt=fmt)
    return await asyncio.to_thread(_pcm_to_silk_sync, pcm, 24000)


async def audio_to_ogg_opus(data: bytes, source_fmt: str = "") -> bytes:
    """将音频转为 OGG/Opus（Telegram sendVoice 推荐格式）"""
    fmt = detect_audio_format(data, fallback=source_fmt)
    if fmt == "ogg":
        return data
    try:
        return await asyncio.to_thread(_encode_ogg_opus_pyav, data)
    except ImportError:
        pass
    except Exception as e:
        logger.debug("PyAV 转码 OGG/Opus 失败，尝试回退 ffmpeg: %s", e)

    return await _run_ffmpeg(
        data,
        ["-c:a", "libopus", "-ac", "1", "-ar", "48000", "-f", "ogg"],
    )


async def transcode_for_platform(
    data: bytes,
    source_fmt: str,
    platform: str,
    *,
    onebot_silk: bool = False,
) -> tuple[bytes, str]:
    """按目标平台自动将 TTS 音频转码为平台要求格式，返回 (bytes, ext)"""
    plat = (platform or "").lower()
    fmt = detect_audio_format(data, fallback=source_fmt or "mp3")

    if plat == "qq":
        silk = await audio_to_silk(data, source_fmt=fmt)
        return silk, "silk"

    if plat in ("telegram", "feishu"):
        try:
            ogg = await audio_to_ogg_opus(data, source_fmt=fmt)
            return ogg, "ogg"
        except AudioTranscodeError as e:
            logger.warning("%s OGG/Opus 转码不可用，回退原始 %s 格式发送: %s", plat, fmt, e)
            return data, fmt

    if plat in ("onebot", "onebot12") and onebot_silk:
        silk = await audio_to_silk(data, source_fmt=fmt)
        return silk, "silk"

    return data, fmt
