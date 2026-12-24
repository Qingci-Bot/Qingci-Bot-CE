# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置图片生成插件 - /image 或 /画图 命令

调用 litellm.aimage_generation 生成图片：
- 独立于主 LLM 配置，读取 config.image（ImageConfig）
- image.api_key 为空时回退 llm.api_key
- 成功后以 OneBot 12 标准图片消息段回复（同时携带 file_id 与 file，兼容全平台）
- 开关关闭（image.enabled=False，默认）时零行为变化，仅回复未启用提示
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from ....core.tasks import spawn_background_task
from ....llm.tools import ToolRegistry, add_reply_attachment, get_current_chat_context
from ...base import PluginBase
from ...matcher import MatcherContext, on_command
from ...rule import rate_limit

logger = logging.getLogger("qingci-bot.plugin.imagegen")


class ImageGenPlugin(PluginBase):
    """AI 绘图插件（Matcher + Tool + Exports + EventBus）"""

    name = "imagegen"
    category = "工具"
    version = "1.1.0"
    author = "Qingci-Bot CE"
    description = "AI 绘图（支持 /image 命令与对话工具生图）"

    def __init__(self) -> None:
        super().__init__()
        self._runtime_disabled: bool = False
        self._registered_tools: dict[str, Callable[..., Any]] = {}

    def _image_cfg(self) -> Any:
        cfg = getattr(self.bot, "config", None) if self.bot is not None else self.config
        return getattr(cfg, "image", None) if cfg is not None else None

    def _llm_cfg(self) -> Any:
        cfg = getattr(self.bot, "config", None) if self.bot is not None else self.config
        return getattr(cfg, "llm", None) if cfg is not None else None

    def _is_active(self) -> bool:
        if not self.enabled or self._runtime_disabled:
            return False
        img_cfg = self._image_cfg()
        return bool(img_cfg is not None and getattr(img_cfg, "enabled", False))

    def _resolve_tool_registry(self) -> ToolRegistry | None:
        registry = self.tool_registry
        if registry is None and self.bot is not None:
            registry = getattr(self.bot, "tool_registry", None)
        if registry is None and self.llm is not None:
            registry = getattr(self.llm, "tool_registry", None)
        return registry

    def _sync_runtime_bindings(self) -> None:
        if self._is_active():
            self._register_llm_tools()
        else:
            self._unregister_llm_tools()

    def _register_llm_tools(self) -> None:
        registry = self._resolve_tool_registry()
        if registry is None:
            return
        handler = self._tool_image_generate
        try:
            registry.register(
                name="image_generate",
                description=(
                    "根据中文或英文画面描述生成图片。"
                    "当用户明确要求画图、生成插画/海报/头像等图片时调用。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "prompt": {
                            "type": "string",
                            "description": "图片画面描述提示词",
                        }
                    },
                    "required": ["prompt"],
                },
                handler=handler,
                replace=True,
            )
            self._registered_tools["image_generate"] = handler
        except Exception:
            logger.exception("注册绘图工具 image_generate 失败")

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
                    logger.debug(f"注销绘图工具 {tool_name} 失败", exc_info=True)
        self._registered_tools.clear()

    async def _publish(self, event_type: str, **data: Any) -> None:
        bus = self.event_bus
        if bus is None and self.bot is not None:
            bus = getattr(self.bot, "event_bus", None)
        if bus is None:
            return
        try:
            await bus.publish(event_type, **data)
        except Exception:
            logger.debug(f"发布绘图事件 {event_type} 失败", exc_info=True)

    def get_status_summary(self) -> dict[str, Any]:
        """返回 AI 绘图运行摘要（零 DB 查询）"""
        img_cfg = self._image_cfg()
        model = str(getattr(img_cfg, "model", "") or "dall-e-3") if img_cfg else "dall-e-3"
        return {
            "enabled": self.enabled,
            "active": self._is_active(),
            "model": model,
        }

    # ============ 生命周期 ============

    async def on_load(self):
        logger.info("图片生成插件已加载")
        self._runtime_disabled = False
        self.export("generate", self.service_generate)
        self.export("is_enabled", self.service_is_enabled)
        self.export("status", self.get_status_summary)
        self._sync_runtime_bindings()
        if self.matchers is None:
            self.matchers = []
        self.matchers.append(
            on_command(
                ("image", "画图"),
                rule=rate_limit(),
                description="AI 绘图（需开启 image.enabled）",
                priority=1,
            )(self._cmd_image)
        )

    async def on_unload(self):
        self._unregister_llm_tools()
        logger.info("图片生成插件已卸载")

    async def on_disable(self) -> None:
        self._runtime_disabled = True
        self._unregister_llm_tools()
        logger.info("图片生成插件已禁用")

    async def on_enable(self) -> None:
        self._runtime_disabled = False
        self._sync_runtime_bindings()
        logger.info("图片生成插件已启用")

    async def on_config_update(self) -> None:
        self._sync_runtime_bindings()

    # ============ 核心绘图逻辑 ============

    async def _generate_image(
        self,
        prompt: str,
        *,
        user_id: int | str = 0,
        group_id: int | str = 0,
        message_type: str = "private",
    ) -> str:
        text = (prompt or "").strip()
        if not text:
            raise ValueError("提示词不能为空")
        image_cfg = self._image_cfg()
        if image_cfg is None or not getattr(image_cfg, "enabled", False):
            raise RuntimeError("图片生成未启用，请先在设置中开启 image.enabled")

        api_key = getattr(image_cfg, "api_key", "") or ""
        llm_cfg = self._llm_cfg()
        if not api_key and llm_cfg is not None:
            api_key = getattr(llm_cfg, "api_key", "") or ""
        if not api_key:
            raise RuntimeError(
                "图片生成失败：未配置 image.api_key（且无可回退的 llm.api_key），请先在设置中配置"
            )

        import litellm

        model = getattr(image_cfg, "model", "") or "dall-e-3"
        kwargs: dict[str, Any] = {"model": model, "prompt": text}
        if api_key:
            kwargs["api_key"] = api_key
        api_url = getattr(image_cfg, "api_url", "") or ""
        if api_url:
            kwargs["api_base"] = api_url
        resp = await litellm.aimage_generation(**kwargs)

        url = ""
        data = getattr(resp, "data", None) if resp is not None else None
        if data:
            item = data[0]
            if isinstance(item, dict):
                url = item.get("url") or ""
                b64 = item.get("b64_json") or ""
            else:
                url = getattr(item, "url", "") or ""
                b64 = getattr(item, "b64_json", "") or ""
            if not url and b64:
                url = f"base64://{b64}"
        if not url:
            logger.warning(f"图片生成返回无图片地址: user_id={user_id}")
            raise RuntimeError("图片生成失败：接口未返回图片内容，请稍后重试")

        db = getattr(self.bot, "db", None) if self.bot is not None else self.db
        if db is not None:
            session_key = (
                f"group:{group_id}:{user_id}" if message_type == "group" else f"private:{user_id}"
            )
            try:
                spawn_background_task(
                    db.save_usage(
                        session_key=session_key,
                        user_id=user_id,
                        model=model,
                        prompt_tokens=0,
                        completion_tokens=0,
                        source="image",
                    ),
                    name="save_usage_image",
                )
            except Exception:
                logger.warning("提交图片生成用量记录失败", exc_info=True)

        await self._publish(
            "imagegen.generated",
            prompt=text,
            model=model,
            user_id=user_id,
            is_base64=url.startswith("base64://"),
        )
        return url

    # ============ 跨插件导出服务（exports） ============

    async def service_generate(
        self,
        prompt: str,
        *,
        user_id: int | str = 0,
        group_id: int | str = 0,
        message_type: str = "private",
    ) -> str:
        return await self._generate_image(
            prompt, user_id=user_id, group_id=group_id, message_type=message_type
        )

    def service_is_enabled(self) -> bool:
        return self._is_active()

    # ============ LLM Function Calling 工具 ============

    async def _tool_image_generate(self, prompt: str) -> str:
        """LLM 可调用的 AI 绘图工具（禁止将原始 base64 注入上下文）"""
        if not self._is_active():
            return "图片生成当前未启用。"
        call_ctx = get_current_chat_context()
        user_id = call_ctx.user_id if call_ctx is not None else 0
        group_id = call_ctx.group_id if call_ctx is not None else 0
        message_type = call_ctx.message_type if call_ctx is not None else "private"
        try:
            url = await self._generate_image(
                prompt,
                user_id=user_id,
                group_id=group_id,
                message_type=message_type,
            )
        except Exception as e:
            return f"图片生成失败：{e}"
        seg = {"type": "image", "data": {"file_id": url, "file": url}}
        if add_reply_attachment(seg):
            return "图片已生成并附带在本次回复中直接发送给用户，无需重复输出链接或 base64。"
        if url.startswith("base64://"):
            return (
                "图片已生成（该绘图接口返回内联 base64 数据，无法直接以文本链接展示，"
                "请引导用户发送 /image <提示词> 获取原图）。"
            )
        return f"图片已生成：{url}"

    # ============ 命令处理器 ============

    async def _cmd_image(self, ctx: MatcherContext) -> str | list[dict]:
        """处理 /image <提示词> 命令"""
        assert self.bot is not None  # 运行时由 on_bot_connect 注入，仅类型收缩
        prompt = (ctx.args or "").strip()
        if not prompt:
            return "用法: /image <提示词>，例如: /image 一只在竹林里喝茶的熊猫"

        try:
            url = await self._generate_image(
                prompt,
                user_id=ctx.user_id,
                group_id=ctx.group_id,
                message_type=ctx.message_type,
            )
        except RuntimeError as e:
            return str(e)
        except Exception as e:
            logger.exception(f"图片生成失败: user_id={ctx.user_id}")
            return f"图片生成失败: {e}"

        # 返回标准 v12 图片消息段（同时附带 file_id 与 file，兼容 OB11 / OB12 / Telegram / QQ）
        return [{"type": "image", "data": {"file_id": url, "file": url}}]
