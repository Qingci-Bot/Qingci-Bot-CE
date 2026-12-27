# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置插件共享运行期 Mixin

收拢内置插件重复实现的工具注册/注销、ToolRegistry/Scheduler/EventBus 解析与
运行期绑定同步逻辑。文件名以下划线开头，``PluginManager.load_builtin()`` 的
``pkgutil`` 扫描会自动跳过本模块。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from ...llm.tools import ToolRegistry

logger = logging.getLogger("qingci-bot.plugin.runtime")

ToolSpec = tuple[str, str, dict[str, Any], Callable[..., Any]]


class BuiltinRuntimeMixin:
    """为内置插件提供 ToolRegistry / Scheduler / EventBus 解析与工具绑定复用"""

    # 由宿主 PluginBase 提供；仅作类型声明避免 mypy 报错
    name: str
    bot: Any
    llm: Any
    tool_registry: Any
    scheduler: Any
    event_bus: Any
    _registered_tools: dict[str, Callable[..., Any]]

    def _resolve_tool_registry(self) -> ToolRegistry | None:
        registry = getattr(self, "tool_registry", None)
        if registry is None and getattr(self, "bot", None) is not None:
            registry = getattr(self.bot, "tool_registry", None)
        if registry is None and getattr(self, "llm", None) is not None:
            registry = getattr(self.llm, "tool_registry", None)
        return registry

    def _resolve_scheduler(self) -> Any:
        scheduler = getattr(self, "scheduler", None)
        if scheduler is None and getattr(self, "bot", None) is not None:
            scheduler = getattr(self.bot, "scheduler", None)
        return scheduler

    def _is_tool_binding_active(self) -> bool:
        """默认跟随插件 ``_is_active()``；插件可覆写（如 voice 的 ``_is_tts_active``）。"""
        checker = getattr(self, "_is_active", None)
        return bool(checker()) if callable(checker) else True

    def _sync_runtime_bindings(self) -> None:
        register = getattr(self, "_register_llm_tools", None)
        if self._is_tool_binding_active():
            if callable(register):
                register()
        else:
            self._unregister_llm_tools()

    def _register_tool_specs(
        self,
        specs: Sequence[ToolSpec],
        *,
        log: logging.Logger | None = None,
        label: str = "",
    ) -> None:
        """批量注册 LLM 工具（位置参数兼容真实 ToolRegistry 与简化测试替身）。"""
        registry = self._resolve_tool_registry()
        if registry is None:
            return
        active_logger = log or logger
        prefix = f"{label}工具" if label else "工具"
        for tool_name, desc, params, handler in specs:
            try:
                registry.register(tool_name, desc, params, handler, replace=True)
                self._registered_tools[tool_name] = handler
            except Exception:
                active_logger.exception(f"注册{prefix} {tool_name} 失败")

    def _unregister_llm_tools(self) -> None:
        if not self._registered_tools:
            return
        registry = self._resolve_tool_registry()
        if registry is not None:
            for tool_name, handler in list(self._registered_tools.items()):
                try:
                    registry.unregister(tool_name, handler=handler)
                except TypeError:
                    # 兼容未扩展 handler 参数的自定义 registry 替身
                    registry.unregister(tool_name)
                except Exception:
                    logger.debug(f"注销工具 {tool_name} 失败", exc_info=True)
        self._registered_tools.clear()

    async def _publish(self, event_type: str, **data: Any) -> None:
        bus = getattr(self, "event_bus", None)
        if bus is None and getattr(self, "bot", None) is not None:
            bus = getattr(self.bot, "event_bus", None)
        if bus is None:
            return
        try:
            await bus.publish(event_type, **data)
        except Exception:
            logger.debug(f"发布插件事件 {event_type} 失败", exc_info=True)
