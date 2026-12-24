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
from collections.abc import Callable
from typing import Any

from ....audio import EDGE_VOICES, VoiceService, build_voice_segment
from ....llm.tools import ToolRegistry, add_reply_attachment, get_current_chat_context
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
        self._registered_tools: dict[str, Callable[..., Any]] = {}

    def _resolve_tool_registry(self) -> ToolRegistry | None:
        registry = self.tool_registry
        if registry is None and self.bot is not None:
            registry = getattr(self.bot, "tool_registry", None)
        if registry is None and self.llm is not None:
            registry = getattr(self.llm, "tool_registry", None)
        return registry

    def _is_tts_active(self) -> bool:
        voice_cfg = self._voice_cfg()
        return bool(
            self.enabled
            and not self._runtime_disabled
            and voice_cfg is not None
            and getattr(voice_cfg, "enabled", False)
            and getattr(getattr(voice_cfg, "tts", None), "enabled", False)
        )

    def _sync_runtime_bindings(self) -> None:
        if self._is_tts_active():
            self._register_llm_tools()
        else:
            self._unregister_llm_tools()

    def _register_llm_tools(self) -> None:
        registry = self._resolve_tool_registry()
        if registry is None:
            return
        handler = self._tool_voice_speak
        try:
            registry.register(
                name="voice_speak",
                description=(
                    "将一段回复文本合成为语音并随本次回复发送。"
                    "当用户明确要求发语音、读出来或用语音回复时调用。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {
                            "type": "string",
                            "description": "要合成为语音朗读的文本内容",
                        }
                    },
                    "required": ["text"],
                },
                handler=handler,
                replace=True,
            )
            self._registered_tools["voice_speak"] = handler
        except Exception:
            logger.exception("注册语音工具 voice_speak 失败")

    def _unregister_llm_tools(self) -> None:
        if not self._registered_tools:
            return
        registry = self._resolve_tool_registry()
        if registry is not None:
            for tool_name, handler in list(self._registered_tools.items()):
                try:
                    registry.unregister(tool_name, handler=handler)
                except TypeError:
                    registry.unregister(tool_name)
                except Exception:
                    logger.debug(f"注销语音工具 {tool_name} 失败", exc_info=True)
        self._registered_tools.clear()

    async def _tool_voice_speak(self, text: str) -> str:
        """LLM 可调用的语音合成工具：直接通过附件通道随回复发语音"""
        if not self._is_tts_active():
            return "语音合成功能当前未启用。"
        content = (text or "").strip()
        if not content:
            return "请提供要朗读的文本。"
        call_ctx = get_current_chat_context()
        platform = call_ctx.platform if call_ctx is not None else ""
        try:
            audio_bytes, _ = await self.service_synthesize(content, platform)
        except Exception as e:
            return f"语音合成失败：{e}"
        seg = build_voice_segment(audio_bytes)[0]
        if add_reply_attachment(seg):
            return "语音已合成并附带在本次回复中发送给用户。"
        return "语音已合成（当前环境不支持直接附带语音段，请使用 /tts 命令）。"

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
        self._sync_runtime_bindings()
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
        self._unregister_llm_tools()
        logger.info("语音插件已卸载")

    async def on_disable(self) -> None:
        self._runtime_disabled = True
        self._unregister_llm_tools()
        logger.info("语音插件已禁用（对话语音收发同步停用）")

    async def on_enable(self) -> None:
        self._runtime_disabled = False
        self._sync_runtime_bindings()
        logger.info("语音插件已启用")

    async def on_config_update(self) -> None:
        self._sync_runtime_bindings()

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
