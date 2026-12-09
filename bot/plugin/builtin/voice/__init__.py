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

from ....audio import EDGE_VOICES, VoiceService, build_voice_segment
from ...base import PluginBase
from ...matcher import MatcherContext, on_command
from ...rule import rate_limit

logger = logging.getLogger("qingci-bot.plugin.voice")


class VoicePlugin(PluginBase):
    """语音合成与管理插件"""

    name = "voice"
    category = "工具"
    version = "1.0.0"
    author = "Qingci-Bot CE"
    description = "语音收发（TTS 语音合成 / 音色查看）"

    async def on_load(self):
        logger.info("语音插件已加载")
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

    async def _cmd_tts(self, ctx: MatcherContext) -> str | list[dict]:
        """处理 /tts <文本> 或 /tts list 命令"""
        assert self.bot is not None
        args = (ctx.args or "").strip()
        if not args:
            return "用法: /tts <要朗读的文本>，发送 /tts 音色 查看常用内置音色"

        voice_cfg = getattr(self.bot.config, "voice", None)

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

        service = VoiceService()
        try:
            audio_bytes, _ = await service.synthesize_for_platform(
                self.bot,
                args,
                ctx.platform or "",
            )
        except Exception as e:
            logger.warning("语音合成失败: user_id=%s err=%s", ctx.user_id, e)
            return f"语音合成失败：{e}"

        return build_voice_segment(audio_bytes)
