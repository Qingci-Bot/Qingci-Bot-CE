# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""语音收发统一服务门面

职责：
1. 从 MessageContext 提取语音段（兼容 v12 `voice` 与 v11 `record`）
2. 按平台规则下载音频字节（QQ 优先 wav_url / Telegram get_file / OneBot url+get_record+get_file）
3. 调用 STT 转文字，供聊天插件或命令复用
4. 调用 TTS 合成语音并按目标平台自动转码，封装为标准 v12 `voice` 消息段
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Any

import httpx

from ..config import VoiceConfig
from .stt import STTError, transcribe_audio
from .transcode import detect_audio_format, transcode_for_platform
from .tts import TTSError, clean_text_for_tts, synthesize_speech

logger = logging.getLogger("qingci-bot.audio.service")


def extract_voice_segments(ctx: Any) -> list[dict[str, Any]]:
    """提取消息上下文中的所有语音段（兼容 v12 voice 与 v11 record）"""
    segments = getattr(ctx, "segments", None) or []
    result: list[dict[str, Any]] = []
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        if seg.get("type") in ("voice", "record"):
            data = seg.get("data")
            if isinstance(data, dict):
                result.append(data)
    return result


def has_voice_segment(ctx: Any) -> bool:
    """判断消息上下文是否包含语音段"""
    return bool(extract_voice_segments(ctx))


async def _download_http(url: str, *, max_bytes: int, timeout: float) -> bytes:
    """带大小上限流式下载音频，避免超大文件撑爆内存"""
    buf = bytearray()
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise STTError(f"语音文件超过大小上限 ({max_bytes} bytes)")
    except STTError:
        raise
    except httpx.HTTPError as e:
        raise STTError(f"下载语音失败: {e}") from e
    return bytes(buf)


def _read_inline_or_local(ref: str, *, max_bytes: int) -> bytes | None:
    """解析 base64://、data: URI 或本地文件路径；无法解析返回 None"""
    if ref.startswith("base64://"):
        raw = base64.b64decode(ref[len("base64://") :])
        if len(raw) > max_bytes:
            raise STTError(f"语音数据超过大小上限 ({max_bytes} bytes)")
        return raw
    if ref.startswith("data:"):
        _, _, payload = ref.partition(",")
        raw = base64.b64decode(payload)
        if len(raw) > max_bytes:
            raise STTError(f"语音数据超过大小上限 ({max_bytes} bytes)")
        return raw
    if ref.startswith("file://"):
        ref = ref[len("file://") :]
    path = Path(ref)
    if path.is_file():
        size = path.stat().st_size
        if size > max_bytes:
            raise STTError(f"本地语音文件超过大小上限 ({max_bytes} bytes)")
        return path.read_bytes()
    return None


async def download_voice(
    conn: Any,
    seg_data: dict[str, Any],
    *,
    platform: str,
    max_bytes: int = 10 * 1024 * 1024,
    timeout: float = 30.0,
) -> tuple[bytes, str]:
    """根据平台特性下载语音字节，返回 (audio_bytes, fmt)"""
    plat = (platform or "").lower()

    # 1. QQ 官方平台自带转换好的 wav_url，优先使用可免去 SILK 解码
    candidates: list[str] = []
    if plat == "qq" and seg_data.get("wav_url"):
        candidates.append(str(seg_data["wav_url"]))
    for key in ("url", "file", "file_id"):
        val = str(seg_data.get(key) or "").strip()
        if val and val not in candidates:
            candidates.append(val)

    # 先尝试直接 URL / base64 / 本地路径
    for ref in candidates:
        if ref.startswith(("http://", "https://")):
            data = await _download_http(ref, max_bytes=max_bytes, timeout=timeout)
            return data, detect_audio_format(data)
        local = _read_inline_or_local(ref, max_bytes=max_bytes)
        if local is not None:
            return local, detect_audio_format(local)

    # 2. 需要通过平台 API 解析 file_id（Telegram get_file / OneBot get_record / get_file）
    file_id = str(seg_data.get("file_id") or seg_data.get("file") or "").strip()
    if not file_id or conn is None or not hasattr(conn, "call_api"):
        raise STTError("无法获取语音文件内容（缺少可用 URL 或平台连接）")

    info: dict[str, Any] | None = None
    if plat in ("onebot", "onebot12"):
        # OneBot 11 优先尝试 get_record(out_format="wav")，部分协议端可直接返回转好的 WAV
        try:
            res = await conn.call_api("get_record", {"file": file_id, "out_format": "wav"})
            if isinstance(res, dict):
                info = res.get("data", res) if isinstance(res.get("data"), dict) else res
        except Exception:
            logger.debug("get_record 调用失败，回退 get_file: file_id=%s", file_id)

    if info is None:
        try:
            res = await conn.call_api("get_file", {"file_id": file_id, "file": file_id})
            if isinstance(res, dict):
                info = res.get("data", res) if isinstance(res.get("data"), dict) else res
        except Exception as e:
            raise STTError(f"调用平台 get_file 失败: {e}") from e

    if not isinstance(info, dict):
        raise STTError("平台未返回有效的语音文件信息")

    for key in ("url", "file", "path"):
        val = str(info.get(key) or "").strip()
        if not val:
            continue
        if val.startswith(("http://", "https://")):
            data = await _download_http(val, max_bytes=max_bytes, timeout=timeout)
            return data, detect_audio_format(data)
        local = _read_inline_or_local(val, max_bytes=max_bytes)
        if local is not None:
            return local, detect_audio_format(local)

    if info.get("base64"):
        raw = base64.b64decode(str(info["base64"]))
        if len(raw) > max_bytes:
            raise STTError(f"语音数据超过大小上限 ({max_bytes} bytes)")
        return raw, detect_audio_format(raw)

    raise STTError("平台返回的文件信息中缺少可读取的音频数据")


def build_voice_segment(audio_bytes: bytes) -> list[dict[str, Any]]:
    """构造标准 v12 语音消息段（同时附带 file_id 与 file，兼容全平台适配器）"""
    b64 = base64.b64encode(audio_bytes).decode("ascii")
    ref = f"base64://{b64}"
    return [{"type": "voice", "data": {"file_id": ref, "file": ref}}]


class VoiceService:
    """语音收发核心服务（无状态，按运行时 config 热读取配置）"""

    @staticmethod
    def _voice_cfg(bot: Any) -> VoiceConfig | None:
        cfg = getattr(bot, "config", None)
        return getattr(cfg, "voice", None)

    @staticmethod
    def _llm_fallbacks(bot: Any) -> tuple[str, str]:
        cfg = getattr(bot, "config", None)
        llm = getattr(cfg, "llm", None)
        return (
            str(getattr(llm, "api_key", "") or ""),
            str(getattr(llm, "api_url", "") or ""),
        )

    async def transcribe_context(self, bot: Any, ctx: Any) -> str:
        """从消息上下文中下载语音并转写为文本；多段语音按顺序拼接"""
        vcfg = self._voice_cfg(bot)
        if vcfg is None or not vcfg.enabled or not vcfg.stt.enabled:
            return ""

        segments = extract_voice_segments(ctx)
        if not segments:
            return ""

        platform = str(getattr(ctx, "platform", "") or "")
        platforms = getattr(bot, "platforms", None) or {}
        conn = platforms.get(platform, getattr(bot, "connection", None))
        fallback_key, fallback_url = self._llm_fallbacks(bot)

        texts: list[str] = []
        for seg_data in segments:
            audio_bytes, fmt = await download_voice(
                conn,
                seg_data,
                platform=platform,
                max_bytes=vcfg.stt.max_bytes,
                timeout=vcfg.stt.timeout,
            )
            text = await transcribe_audio(
                audio_bytes,
                vcfg.stt,
                source_fmt=fmt,
                fallback_api_key=fallback_key,
                fallback_api_url=fallback_url,
            )
            if text:
                texts.append(text)
        return " ".join(texts).strip()

    async def synthesize_for_platform(
        self,
        bot: Any,
        text: str,
        platform: str,
        *,
        voice_override: str = "",
        clean_markdown: bool | None = None,
    ) -> tuple[bytes, str]:
        """将文本合成为目标平台可直接发送的语音字节，返回 (bytes, ext)"""
        vcfg = self._voice_cfg(bot)
        if vcfg is None or not vcfg.enabled or not vcfg.tts.enabled:
            raise TTSError("语音合成未启用，请先在设置中开启 voice.enabled 与 voice.tts.enabled")

        should_clean = vcfg.strip_markdown if clean_markdown is None else clean_markdown
        spoken = clean_text_for_tts(text) if should_clean else text.strip()
        if not spoken:
            raise TTSError("清洗后的朗读文本为空")

        fallback_key, fallback_url = self._llm_fallbacks(bot)
        raw_audio, fmt = await synthesize_speech(
            spoken,
            vcfg.tts,
            voice_override=voice_override,
            fallback_api_key=fallback_key,
            fallback_api_url=fallback_url,
        )
        return await transcode_for_platform(
            raw_audio,
            fmt,
            platform,
            onebot_silk=vcfg.transcode_onebot_silk,
        )

    async def synthesize_reply_segments(
        self,
        bot: Any,
        text: str,
        platform: str,
        *,
        incoming_is_voice: bool = False,
    ) -> list[dict[str, Any]] | None:
        """按 reply_mode 决定是否将聊天回复转为语音消息段；不满足或失败回退时返回 None"""
        vcfg = self._voice_cfg(bot)
        if vcfg is None or not vcfg.enabled or not vcfg.tts.enabled:
            return None

        mode = vcfg.reply_mode
        if mode == "off":
            return None
        if mode == "reply_voice" and not incoming_is_voice:
            return None

        spoken = clean_text_for_tts(text) if vcfg.strip_markdown else text.strip()
        if not spoken:
            return None
        if vcfg.max_tts_chars > 0 and len(spoken) > vcfg.max_tts_chars:
            logger.info(
                "回复长度 %d 超过 voice.max_tts_chars=%d，回退纯文本回复",
                len(spoken),
                vcfg.max_tts_chars,
            )
            return None

        try:
            audio_bytes, _ = await self.synthesize_for_platform(
                bot,
                spoken,
                platform,
                clean_markdown=False,
            )
            return build_voice_segment(audio_bytes)
        except Exception as e:
            if vcfg.send_text_fallback:
                logger.warning("语音回复合成/转码失败，已回退纯文本发送: %s", e)
                return None
            raise
