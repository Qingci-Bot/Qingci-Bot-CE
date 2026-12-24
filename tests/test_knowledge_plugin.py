# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""知识库插件（knowledge）联动测试：工具隔离、多格式上传、命名空间、EventBus 与热更新"""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace

import yaml
from fastapi.testclient import TestClient

from bot.core.bot import QingciBot
from bot.llm.tools import ChatCallContext, current_chat_context
from bot.plugin.matcher import MatcherContext
from bot.rag import KnowledgeStore
from bot.rag.extractors import MAX_UPLOAD_BYTES

os.environ.setdefault("QINGCI_TEST", "1")


def _write_config(tmp_path: Path, **extra) -> Path:
    from api.auth import set_config_path

    cfg_path = tmp_path / "config.yaml"
    data = {"api_key": "", "bot": {"admin_users": []}, **extra}
    cfg_path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    set_config_path(cfg_path)
    return cfg_path


def _make_docx_bytes(text: str) -> bytes:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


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

    # 群聊上下文自动隔离命名空间，防跨群泄露
    await exports["add_document"]("secret_1", "秘密暗号 蓝鲸号", namespace="group_111")
    await exports["add_document"]("secret_2", "秘密暗号 红狐号", namespace="group_222")

    tok = current_chat_context.set(
        ChatCallContext(
            session_key="group:111:1",
            user_id=1,
            group_id=111,
            message_type="group",
        )
    )
    try:
        scoped_res = await bot.tool_registry.execute("kb_search", {"query": "秘密暗号"})
    finally:
        current_chat_context.reset(tok)
    assert "蓝鲸号" in scoped_res
    assert "红狐号" not in scoped_res

    hits = await exports["search"]("大肥鱼", top_k=2)
    assert hits and hits[0]["source"] == "guide"
    assert "score" in hits[0]

    reloaded = await exports["reload"]()
    assert reloaded >= 1
    assert any(e[0] == "knowledge.reloaded" for e in events)

    # 禁用后注销工具，启用后恢复
    await bot.plugin_manager.disable("knowledge")
    assert bot.tool_registry.has("kb_search") is False
    await bot.plugin_manager.enable("knowledge")
    assert bot.tool_registry.has("kb_search") is True

    removed = await exports["remove_document"]("guide")
    assert removed is True
    assert any(e[0] == "knowledge.document_removed" and e[1]["name"] == "guide" for e in events)

    await bot.plugin_manager.unload("knowledge")
    assert bot.tool_registry.has("kb_search") is False


async def test_knowledge_web_api_crud_upload_namespaces_and_guards(bot, tmp_path):
    """知识库 Web API 支持命名空间、多格式上传、带分值检索并拦截路径穿越/超限"""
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
        assert ".docx" in st.json()["supported_formats"]

        resp_add = client.post(
            "/api/plugin-web/knowledge/add",
            json={"name": "faq", "content": "支持多平台聊天与知识库检索。"},
        )
        assert resp_add.status_code == 200
        assert resp_add.json()["name"] == "faq"

        # 上传 Markdown 到独立命名空间 group_555
        up_md = client.post(
            "/api/plugin-web/knowledge/upload",
            data={"namespace": "group_555", "overwrite": "false"},
            files={"file": ("handbook.md", "# 群规\n禁止广告刷屏。".encode(), "text/markdown")},
        )
        assert up_md.status_code == 200
        assert up_md.json()["namespace"] == "group_555"
        assert up_md.json()["format"] == "markdown"

        # 上传 DOCX
        up_docx = client.post(
            "/api/plugin-web/knowledge/upload",
            data={"namespace": "group_555", "name": "报销说明"},
            files={
                "file": (
                    "expense.docx",
                    _make_docx_bytes("差旅报销请在周五前提交。"),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert up_docx.status_code == 200
        assert up_docx.json()["name"] == "报销说明"
        assert up_docx.json()["format"] == "docx"

        # 命名空间列表与过滤
        ns_resp = client.get("/api/plugin-web/knowledge/namespaces")
        assert ns_resp.status_code == 200
        ns_names = [item["name"] for item in ns_resp.json()["items"]]
        assert "global" in ns_names and "group_555" in ns_names

        # 同名不覆盖报 400；开启 overwrite 可覆盖
        dup_resp = client.post(
            "/api/plugin-web/knowledge/upload",
            data={"namespace": "group_555", "overwrite": "false"},
            files={"file": ("handbook.md", b"updated", "text/markdown")},
        )
        assert dup_resp.status_code == 400

        ow_resp = client.post(
            "/api/plugin-web/knowledge/upload",
            data={"namespace": "group_555", "overwrite": "true"},
            files={"file": ("handbook.md", b"updated handbook content", "text/markdown")},
        )
        assert ow_resp.status_code == 200

        # 超限上传返回 413
        too_big = client.post(
            "/api/plugin-web/knowledge/upload",
            files={"file": ("big.txt", b"a" * (MAX_UPLOAD_BYTES + 10), "text/plain")},
        )
        assert too_big.status_code == 413

        # 不支持格式返回 400
        bad_ext = client.post(
            "/api/plugin-web/knowledge/upload",
            files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
        )
        assert bad_ext.status_code == 400

        # 路径穿越必须拒绝
        for bad in ("../config", "../../etc/passwd", "a/b", "foo\\bar"):
            assert (
                client.get("/api/plugin-web/knowledge/doc", params={"name": bad}).status_code == 400
            )
        assert (
            client.get(
                "/api/plugin-web/knowledge/list", params={"namespace": "../escape"}
            ).status_code
            == 400
        )

        # 跨命名空间检索隔离与分数回传
        s_global = client.get(
            "/api/plugin-web/knowledge/search",
            params={"q": "差旅报销", "namespace": "global"},
        )
        assert s_global.status_code == 200
        assert s_global.json()["items"] == []

        s_group = client.get(
            "/api/plugin-web/knowledge/search",
            params={"q": "差旅报销", "namespace": "group_555", "include_global": "false"},
        )
        assert s_group.status_code == 200
        assert s_group.json()["items"][0]["source"] == "报销说明"
        assert isinstance(s_group.json()["items"][0]["score"], float)

        resp_del = client.post(
            "/api/plugin-web/knowledge/delete",
            json={"name": "faq", "namespace": "global"},
        )
        assert resp_del.status_code == 200
        assert resp_del.json()["deleted"] is True


async def test_kb_command_namespaces_and_chat_prompt_isolation(bot, tmp_path):
    """/kb 支持 namespaces/--ns/--ns current；ChatPlugin.build_system_prompt 按群隔离 RAG"""
    store = KnowledgeStore(root=tmp_path / "knowledge", mode="keyword")
    bot.knowledge_store = store
    bot.config.rag.enabled = True
    await bot.plugin_manager.load_builtin(bot)
    kb = bot.plugin_manager.get("knowledge")
    chat = bot.plugin_manager.get("chat")
    assert kb is not None and chat is not None

    ctx_g = MatcherContext(
        raw_event={"platform": "qq", "user_id": "1", "group_id": "888", "self_id": "9"},
        type="message",
        detail_type="group",
        message_type="group",
        user_id=1,
        group_id=888,
        self_id=9,
        message_id="m1",
        plain_text="",
        args="--ns current 群资料 八八八专有答案",
    )
    add_msg = await kb._cmd_kb(
        MatcherContext(
            **{
                **ctx_g.__dict__,
                "args": "add --ns current 群资料 八八八专有答案",
            }
        )
    )
    assert "group_888" in add_msg

    ns_msg = await kb._cmd_kb(MatcherContext(**{**ctx_g.__dict__, "args": "namespaces"}))
    assert "group_888" in ns_msg

    # 不同群 build_system_prompt 不应串库
    bot.config.rag.max_inject_chars = 800
    bot.config.rag.include_global = True
    chat.llm = SimpleNamespace(tool_registry=bot.tool_registry)
    chat.config.llm = SimpleNamespace(
        system_prompt="base",
        personas=[],
        default_persona="",
        inject_capabilities=False,
    )
    p_888 = await chat.build_system_prompt(
        session_key="group:888:1", message="八八八专有答案", group_id=888
    )
    p_999 = await chat.build_system_prompt(
        session_key="group:999:1", message="八八八专有答案", group_id=999
    )
    assert "八八八专有答案" in p_888
    assert "八八八专有答案" not in p_999


async def test_reload_runtime_services_rebuilds_rag_hybrid_and_rate_limiter(tmp_path):
    """全局配置变更后 reload_runtime_services 热重建 hybrid knowledge_store 与 rate_limiter"""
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

    bot.config.config.rag.enabled = True
    bot.config.config.rag.mode = "hybrid"
    bot.config.config.rag.hybrid_alpha = 0.7
    bot.config.config.rate_limit.enabled = True
    await bot.reload_runtime_services()

    import importlib.util

    expected_mode = "hybrid" if importlib.util.find_spec("lancedb") is not None else "keyword"
    assert bot.knowledge_store is not None
    assert bot.knowledge_store.mode == expected_mode
    assert bot.knowledge_store.chunk_count >= 1
    assert dummy_plugin.knowledge_store is bot.knowledge_store
    assert bot.rate_limiter is not None
    assert rag_events and rag_events[-1]["enabled"] is True

    bot.config.config.rag.enabled = False
    bot.config.config.rate_limit.enabled = False
    await bot.reload_runtime_services()

    assert bot.knowledge_store is None
    assert dummy_plugin.knowledge_store is None
    assert bot.rate_limiter is None
    assert rag_events[-1]["enabled"] is False
