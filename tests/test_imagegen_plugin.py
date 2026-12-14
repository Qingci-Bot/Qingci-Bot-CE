# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""AI 绘图插件（imagegen）联动测试：工具门控、base64 保护、导出与 EventBus"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock


async def test_imagegen_tool_gating_exports_and_base64_protection(bot, monkeypatch):
    """image_generate 工具受 image.enabled 门控，不泄露 base64 到 LLM 上下文，并发布事件"""
    events: list[tuple[str, dict]] = []

    async def _on_gen(evt: str, data: dict) -> None:
        events.append((evt, data))

    await bot.event_bus.subscribe("imagegen.generated", _on_gen)

    # 1. 默认关闭：不注册 image_generate 工具
    await bot.plugin_manager.load_builtin(bot)
    plugin = bot.plugin_manager.get("imagegen")
    assert plugin is not None
    assert bot.tool_registry.has("image_generate") is False

    # 2. 开启后 via on_config_update 动态注册工具
    bot.config.image.enabled = True
    bot.config.image.api_key = "test-img-key"
    await plugin.on_config_update()
    assert bot.tool_registry.has("image_generate") is True

    # Mock litellm：首次返回 URL，第二次返回 b64_json
    fake_litellm = SimpleNamespace(
        aimage_generation=AsyncMock(
            side_effect=[
                SimpleNamespace(
                    data=[SimpleNamespace(url="https://img.example/1.png", b64_json="")]
                ),
                SimpleNamespace(data=[SimpleNamespace(url="", b64_json="QUJDREVGRw==")]),
            ]
        )
    )
    monkeypatch.setitem(sys.modules, "litellm", fake_litellm)

    # URL 形态可返回链接
    res_url = await bot.tool_registry.execute("image_generate", {"prompt": "一只猫"})
    assert "https://img.example/1.png" in res_url
    assert events and events[-1][1]["is_base64"] is False

    # base64 形态禁止把原始 base64 字符串塞进 LLM 上下文
    res_b64 = await bot.tool_registry.execute("image_generate", {"prompt": "一只狗"})
    assert "QUJDREVGRw==" not in res_b64
    assert "/image" in res_b64
    assert events[-1][1]["is_base64"] is True

    # 跨插件导出
    exports = plugin.get_exports("imagegen")
    assert exports is not None
    assert exports["is_enabled"]() is True
    assert exports["status"]()["active"] is True

    # 禁用与卸载均注销工具
    await bot.plugin_manager.disable("imagegen")
    assert bot.tool_registry.has("image_generate") is False
    await bot.plugin_manager.enable("imagegen")
    assert bot.tool_registry.has("image_generate") is True
    await bot.plugin_manager.unload("imagegen")
    assert bot.tool_registry.has("image_generate") is False
