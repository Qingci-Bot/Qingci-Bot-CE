# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置语音插件 - /tts 或 /语音 命令

通过核心 VoiceService 合成语音并按目标平台自动转码发送：
- 支持 Edge-TTS（免费免 Key）、OpenAI 兼容 TTS、GPT-SoVITS、Fish Audio
- 自动适配各平台格式（QQ 官方 → SILK、Telegram → OGG/Opus、OneBot → MP3/SILK）
- 开关关闭（voice.enabled=False，默认）时零行为变化，仅回复未启用提示
"""

from __future__ import annotations

import logging
from typing import Any

from ....audio import EDGE_VOICES, VoiceService, build_voice_segment
from ...base import PluginBase
from ...matcher import MatcherContext, on_command
from ...rule import rate_limit

logger = logging.getLogger("qingci-bot.plugin.voice")


class VoicePlugin(PluginBase):
    """语音合成与管理插件（Matcher + Exports + EventBus）"""

    name = "voice"
    category = "工具"
    version = "1.1.0"
    author = "Qingci-Bot CE"
    description = "语音收发（TTS 语音合成 / 音色查看）"

    def __init__(self) -> None:
        super().__init__()
        self._runtime_disabled: bool = False

    def _voice_cfg(self) -> Any:
        cfg = getattr(self.bot, "config", None) if self.bot is not None else self.config
        return getattr(cfg, "voice", None) if cfg is not None else None

    async def _publish(self, event_type: str, **data: Any) -> None:
        bus = self.event_bus
        if bus is None and self.bot is not None:
            bus = getattr(self.bot, "event_bus", None)
        if bus is None:
            return
        try:
            await bus.publish(event_type, **data)
        except Exception:
            logger.debug(f"发布语音事件 {event_type} 失败", exc_info=True)

    def get_status_summary(self) -> dict[str, Any]:
        """返回语音服务运行摘要（零 DB 查询）"""
        voice_cfg = self._voice_cfg()
        cfg_enabled = bool(voice_cfg is not None and getattr(voice_cfg, "enabled", False))
        stt_on = bool(
            voice_cfg is not None and getattr(getattr(voice_cfg, "stt", None), "enabled", False)
        )
        tts_cfg = getattr(voice_cfg, "tts", None) if voice_cfg is not None else None
        tts_on = bool(tts_cfg is not None and getattr(tts_cfg, "enabled", False))
        active = bool(
            self.enabled and not self._runtime_disabled and cfg_enabled and (stt_on or tts_on)
        )
        return {
            "enabled": self.enabled,
            "active": active,
            "stt_enabled": bool(active and stt_on),
            "tts_enabled": bool(active and tts_on),
            "tts_provider": str(getattr(tts_cfg, "provider", "edge") or "edge"),
            "reply_mode": str(getattr(voice_cfg, "reply_mode", "off") or "off"),
        }

    # ============ 生命周期 ============

    async def on_load(self):
        logger.info("语音插件已加载")
        self._runtime_disabled = False
        self.export("synthesize", self.service_synthesize)
        self.export("transcribe", self.service_transcribe)
        self.export("list_voices", self.service_list_voices)
        self.export("status", self.get_status_summary)
        if self.matchers is None:
            self.matchers = []
        self.matchers.append(
            on_command(
                ("tts", "语音"),
                rule=rate_limit(),
                description="文字转语音（用法: /tts <文本> 或 /tts 音色）",
                priority=1,
            )(self._cmd_tts)
        )

    async def on_unload(self):
        logger.info("语音插件已卸载")

    async def on_disable(self) -> None:
        self._runtime_disabled = True
        logger.info("语音插件已禁用（对话语音收发同步停用）")

    async def on_enable(self) -> None:
        self._runtime_disabled = False
        logger.info("语音插件已启用")

    async def on_config_update(self) -> None:
        return None

    # ============ 跨插件导出服务（exports） ============

    async def service_synthesize(self, text: str, platform: str = "") -> tuple[bytes, str]:
        voice_cfg = self._voice_cfg()
        if (
            self._runtime_disabled
            or not self.enabled
            or voice_cfg is None
            or not voice_cfg.enabled
            or not voice_cfg.tts.enabled
        ):
            raise RuntimeError("语音功能未启用，请先开启 voice.enabled 与 voice.tts.enabled")
        service = VoiceService()
        audio_bytes, fmt = await service.synthesize_for_platform(self.bot, text, platform)
        await self._publish(
            "voice.synthesized",
            provider=getattr(voice_cfg.tts, "provider", "edge"),
            voice=getattr(voice_cfg.tts, "voice", ""),
            platform=platform,
            bytes=len(audio_bytes),
        )
        return audio_bytes, fmt

    async def service_transcribe(self, ctx: Any) -> str:
        voice_cfg = self._voice_cfg()
        if (
            self._runtime_disabled
            or not self.enabled
            or voice_cfg is None
            or not voice_cfg.enabled
            or not voice_cfg.stt.enabled
        ):
            raise RuntimeError("语音识别未启用，请先开启 voice.enabled 与 voice.stt.enabled")
        service = VoiceService()
        return await service.transcribe_context(self.bot, ctx)

    def service_list_voices(self) -> list[tuple[str, str]]:
        return list(EDGE_VOICES)

    # ============ 命令处理器 ============

    async def _cmd_tts(self, ctx: MatcherContext) -> str | list[dict]:
        """处理 /tts <文本> 或 /tts list 命令"""
        assert self.bot is not None
        args = (ctx.args or "").strip()
        if not args:
            return "用法: /tts <要朗读的文本>，发送 /tts 音色 查看常用内置音色"

        voice_cfg = self._voice_cfg()

        if args.lower() in ("list", "voices", "ls") or args in ("音色", "列表"):
            cur_provider = voice_cfg.tts.provider if voice_cfg else "edge"
            cur_voice = voice_cfg.tts.voice if voice_cfg else "zh-CN-XiaoxiaoNeural"
            lines = [
                f"当前 TTS 引擎：{cur_provider}，当前音色：{cur_voice}",
                "常用 Edge-TTS 中文音色：",
            ]
            for vid, label in EDGE_VOICES:
                lines.append(f"- {vid}：{label}")
            return "\n".join(lines)

        if voice_cfg is None or not voice_cfg.enabled or not voice_cfg.tts.enabled:
            return "语音功能未启用，请先在设置中开启 voice.enabled 与 voice.tts.enabled"

        try:
            audio_bytes, _ = await self.service_synthesize(args, ctx.platform or "")
        except Exception as e:
            logger.warning("语音合成失败: user_id=%s err=%s", ctx.user_id, e)
            return f"语音合成失败：{e}"

        return build_voice_segment(audio_bytes)
