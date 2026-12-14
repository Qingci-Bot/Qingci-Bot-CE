# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""知识库插件（knowledge）联动测试：工具注册、导出、EventBus、Web API 与配置热更新"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import yaml
from fastapi.testclient import TestClient

from bot.core.bot import QingciBot
from bot.rag.knowledge import KnowledgeStore

os.environ.setdefault("QINGCI_TEST", "1")


def _write_config(tmp_path: Path, **extra) -> Path:
    from api.auth import set_config_path

    cfg_path = tmp_path / "config.yaml"
    data = {"api_key": "", "bot": {"admin_users": []}, **extra}
    cfg_path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    set_config_path(cfg_path)
    return cfg_path


async def test_knowledge_tool_lifecycle_exports_and_events(bot, tmp_path):
    """knowledge 插件注册 kb_search 工具、导出服务、发布 EventBus 并随禁用/卸载注销"""
    store = KnowledgeStore(root=tmp_path / "knowledge", mode="keyword")
    bot.knowledge_store = store
    bot.config.rag.enabled = True

    events: list[tuple[str, dict]] = []

    async def _on_event(event_type: str, data: dict) -> None:
        events.append((event_type, data))

    await bot.event_bus.subscribe("knowledge.document_added", _on_event)
    await bot.event_bus.subscribe("knowledge.document_removed", _on_event)
    await bot.event_bus.subscribe("knowledge.reloaded", _on_event)

    await bot.plugin_manager.load_builtin(bot)
    plugin = bot.plugin_manager.get("knowledge")
    assert plugin is not None
    assert bot.tool_registry.has("kb_search") is True

    exports = plugin.get_exports("knowledge")
    assert exports is not None
    added = await exports["add_document"]("guide", "大肥鱼是一个可爱的桌面助手")
    assert added["name"] == "guide"
    assert any(e[0] == "knowledge.document_added" and e[1]["name"] == "guide" for e in events)

    tool_res = await bot.tool_registry.execute("kb_search", {"query": "大肥鱼"})
    assert "大肥鱼" in tool_res
    assert "guide" in tool_res

    hits = await exports["search"]("大肥鱼", top_k=2)
    assert hits and hits[0]["source"] == "guide"

    reloaded = await exports["reload"]()
    assert reloaded >= 1
    assert any(e[0] == "knowledge.reloaded" for e in events)

    # 禁用后注销工具，启用后恢复
    await bot.plugin_manager.disable("knowledge")
    assert bot.tool_registry.has("kb_search") is False
    await bot.plugin_manager.enable("knowledge")
    assert bot.tool_registry.has("kb_search") is True

    # 移除文档触发事件
    removed = await exports["remove_document"]("guide")
    assert removed is True
    assert any(e[0] == "knowledge.document_removed" and e[1]["name"] == "guide" for e in events)

    # 卸载注销工具
    await bot.plugin_manager.unload("knowledge")
    assert bot.tool_registry.has("kb_search") is False


async def test_knowledge_web_api_crud_and_path_traversal_guard(bot, tmp_path):
    """知识库 Web API 支持列表/读取/增删/检索/重载并拦截路径穿越"""
    _write_config(tmp_path)
    store = KnowledgeStore(root=tmp_path / "knowledge", mode="keyword")
    bot.knowledge_store = store
    bot.config.rag.enabled = True
    await bot.plugin_manager.load_builtin(bot)

    from api.server import create_app

    app = create_app()
    bot.plugin_manager.set_web_app(app)

    with TestClient(app) as client:
        st = client.get("/api/plugin-web/knowledge/status")
        assert st.status_code == 200
        assert st.json()["active"] is True

        resp_add = client.post(
            "/api/plugin-web/knowledge/add",
            json={"name": "faq", "content": "支持多平台聊天与知识库检索。"},
        )
        assert resp_add.status_code == 200
        assert resp_add.json()["name"] == "faq"

        resp_list = client.get("/api/plugin-web/knowledge/list")
        assert resp_list.status_code == 200
        assert any(item["name"] == "faq" for item in resp_list.json()["items"])

        resp_doc = client.get("/api/plugin-web/knowledge/doc", params={"name": "faq"})
        assert resp_doc.status_code == 200
        assert "多平台聊天" in resp_doc.json()["content"]

        # 覆盖更新
        resp_overwrite = client.post(
            "/api/plugin-web/knowledge/add",
            json={"name": "faq", "content": "已更新后的多平台知识说明。", "overwrite": True},
        )
        assert resp_overwrite.status_code == 200
        resp_doc2 = client.get("/api/plugin-web/knowledge/doc", params={"name": "faq"})
        assert "已更新后" in resp_doc2.json()["content"]

        # 路径穿越必须拒绝
        for bad in ("../config", "../../etc/passwd", "a/b", "foo\\bar"):
            bad_resp = client.get("/api/plugin-web/knowledge/doc", params={"name": bad})
            assert bad_resp.status_code == 400

        resp_search = client.get("/api/plugin-web/knowledge/search", params={"q": "多平台"})
        assert resp_search.status_code == 200
        assert len(resp_search.json()["items"]) >= 1

        resp_reload = client.post("/api/plugin-web/knowledge/reload")
        assert resp_reload.status_code == 200
        assert resp_reload.json()["reloaded"] is True

        resp_del = client.post("/api/plugin-web/knowledge/delete", json={"name": "faq"})
        assert resp_del.status_code == 200
        assert resp_del.json()["deleted"] is True


async def test_reload_runtime_services_rebuilds_rag_and_rate_limiter(tmp_path):
    """全局配置变更后 reload_runtime_services 热重建 knowledge_store 与 rate_limiter"""
    kb_dir = tmp_path / "kb"
    kb_dir.mkdir()
    (kb_dir / "note.txt").write_text("热更新知识库内容验证", encoding="utf-8")

    cfg_path = _write_config(
        tmp_path,
        rag={"enabled": False, "knowledge_dir": str(kb_dir)},
        rate_limit={"enabled": False, "daily_limit": 20, "cooldown_seconds": 3},
    )
    bot = QingciBot(str(cfg_path))
    assert bot.knowledge_store is None
    assert bot.rate_limiter is None

    dummy_plugin = SimpleNamespace(knowledge_store=None)
    bot.plugin_manager._plugins["dummy"] = dummy_plugin  # type: ignore[assignment]

    rag_events: list[dict] = []

    async def _on_rag(_evt: str, data: dict) -> None:
        rag_events.append(data)

    await bot.event_bus.subscribe("rag.reloaded", _on_rag)

    # 开启 rag 与 rate_limit 并热刷新
    bot.config.config.rag.enabled = True
    bot.config.config.rate_limit.enabled = True
    await bot.reload_runtime_services()

    assert bot.knowledge_store is not None
    assert bot.knowledge_store.chunk_count >= 1
    assert dummy_plugin.knowledge_store is bot.knowledge_store
    assert bot.rate_limiter is not None
    assert rag_events and rag_events[-1]["enabled"] is True

    # 关闭 rag 与 rate_limit 后热清理
    bot.config.config.rag.enabled = False
    bot.config.config.rate_limit.enabled = False
    await bot.reload_runtime_services()

    assert bot.knowledge_store is None
    assert dummy_plugin.knowledge_store is None
    assert bot.rate_limiter is None
    assert rag_events[-1]["enabled"] is False
