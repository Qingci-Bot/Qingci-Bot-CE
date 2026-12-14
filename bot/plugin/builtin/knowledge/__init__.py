# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置知识库管理插件 - /kb 命令（批次 3：轻量 RAG）

命令（权限与现有管理员命令体系一致，均为 SUPERUSER）：
- /kb add <名称> <内容>   新增知识文档（写入知识库目录并重建索引）
- /kb list                列出知识库文档
- /kb search <关键词>     检索知识库（调试用，返回命中片段）
- /kb remove <名称>       删除知识文档
- /kb reload              重新索引知识库目录

rag.enabled 关闭时 knowledge_store 为 None，命令统一提示未启用。
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....llm.tools import ToolRegistry
from ...base import PluginBase
from ...matcher import MatcherContext, on_command
from ...permission import SUPERUSER
from ...subcommands import with_subcommands

logger = logging.getLogger("qingci-bot.plugin.knowledge")

_SUPPORTED_SUFFIXES = (".txt", ".md")
_DOC_NAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,64}(?:\.(?:txt|md))?$")


class KnowledgePlugin(PluginBase):
    """知识库管理插件（Matcher + Tool + WebUI + Exports + EventBus）"""

    name = "knowledge"
    category = "工具"
    version = "1.1.0"
    author = "Qingci-Bot CE"
    description = "轻量知识库管理：文档增删、检索、索引与 Web 管理台"

    def __init__(self) -> None:
        super().__init__()
        self._runtime_disabled: bool = False
        self._registered_tools: dict[str, Callable[..., Any]] = {}

    # ============ 运行期状态与绑定 ============

    def _store(self) -> Any:
        bot_store = getattr(self.bot, "knowledge_store", None) if self.bot is not None else None
        return bot_store if bot_store is not None else self.knowledge_store

    def _is_active(self) -> bool:
        if not self.enabled or self._runtime_disabled:
            return False
        if self._store() is None:
            return False
        rag_cfg = (
            getattr(getattr(self.bot, "config", None), "rag", None)
            if self.bot is not None
            else None
        )
        if rag_cfg is not None and not getattr(rag_cfg, "enabled", True):
            return False
        return True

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
        handler = self._tool_kb_search
        try:
            registry.register(
                name="kb_search",
                description=(
                    "在本地知识库中按关键词或语义检索参考文档片段。"
                    "当需要查阅项目/团队/专属知识或回答具体资料问题时调用。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "要检索的关键词或问题",
                        },
                        "top_k": {
                            "type": "integer",
                            "description": "返回片段数量上限（1-10，默认 3）",
                            "minimum": 1,
                            "maximum": 10,
                        },
                    },
                    "required": ["query"],
                },
                handler=handler,
                replace=True,
            )
            self._registered_tools["kb_search"] = handler
        except Exception:
            logger.exception("注册知识库工具 kb_search 失败")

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
                    logger.debug(f"注销知识库工具 {tool_name} 失败", exc_info=True)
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
            logger.debug(f"发布知识库事件 {event_type} 失败", exc_info=True)

    def get_status_summary(self) -> dict[str, Any]:
        """返回知识库运行摘要（零 DB 查询，仅读内存态）"""
        store = self._store()
        active = self._is_active()
        if store is None:
            return {
                "enabled": self.enabled,
                "active": False,
                "mode": "disabled",
                "documents": 0,
                "chunks": 0,
                "root": "",
            }
        try:
            docs = store.list_documents()
            doc_count = len(docs)
        except Exception:
            doc_count = 0
        try:
            chunk_count = int(getattr(store, "chunk_count", 0) or 0)
        except Exception:
            chunk_count = 0
        return {
            "enabled": self.enabled,
            "active": active,
            "mode": str(getattr(store, "mode", "keyword") or "keyword"),
            "documents": doc_count,
            "chunks": chunk_count,
            "root": str(getattr(store, "root", "") or ""),
        }

    # ============ 生命周期 ============

    async def on_load(self):
        logger.info("知识库插件已加载")
        self._runtime_disabled = False

        # 导出跨插件服务接口
        self.export("search", self.service_search)
        self.export("add_document", self.service_add_document)
        self.export("remove_document", self.service_remove_document)
        self.export("list_documents", self.service_list_documents)
        self.export("reload", self.service_reload)
        self.export("stats", self.get_status_summary)

        self._sync_runtime_bindings()

        if self.matchers is None:
            self.matchers = []
        self.matchers.append(
            with_subcommands(
                on_command(
                    "kb",
                    permission=SUPERUSER,
                    priority=1,
                    description="知识库管理",
                )(self._cmd_kb),
                {
                    "add <名称> <内容>": "添加一篇知识文档",
                    "list": "列出已收录文档",
                    "search <关键词>": "检索知识库",
                    "remove <名称>": "删除指定文档",
                    "reload": "重新加载知识库文件",
                },
            )
        )

        self.register_page(
            "知识库管理",
            icon="📚",
            static_dir=str(Path(__file__).parent / "web"),
        )
        self.register_api("status", self._api_status, description="知识库状态摘要")
        self.register_api("list", self._api_list, description="列出知识库文档")
        self.register_api("doc", self._api_doc, description="读取单篇文档原文")
        self.register_api("add", self._api_add, methods=["POST"], description="新增或覆盖知识文档")
        self.register_api("delete", self._api_delete, methods=["POST"], description="删除知识文档")
        self.register_api("search", self._api_search, description="检索知识库命中片段")
        self.register_api(
            "reload", self._api_reload, methods=["POST"], description="重建知识库索引"
        )

    async def on_unload(self):
        self._unregister_llm_tools()
        logger.info("知识库插件已卸载")

    async def on_disable(self) -> None:
        self._runtime_disabled = True
        self._unregister_llm_tools()
        logger.info("知识库插件已禁用")

    async def on_enable(self) -> None:
        self._runtime_disabled = False
        self._sync_runtime_bindings()
        logger.info("知识库插件已启用")

    async def on_config_update(self) -> None:
        self._sync_runtime_bindings()

    # ============ LLM Function Calling 工具 ============

    async def _tool_kb_search(self, query: str, top_k: int = 3) -> str:
        """LLM 可调用的知识库检索工具"""
        store = self._store()
        if store is None or not self._is_active():
            return "知识库当前未启用。"
        q = (query or "").strip()
        if not q:
            return "请提供非空的检索关键词。"
        try:
            limit = max(1, min(10, int(top_k)))
        except (TypeError, ValueError):
            limit = 3
        hits = await store.search_async(q, top_k=limit)
        if not hits:
            return "知识库中未检索到与该问题相关的内容。"
        lines = [f"{i}. [《{c.source}》] {c.text}" for i, c in enumerate(hits, 1)]
        return "\n".join(lines)

    # ============ 跨插件导出服务（exports） ============

    async def service_search(self, query: str, top_k: int = 3) -> list[dict[str, str]]:
        store = self._store()
        if store is None or not (query or "").strip():
            return []
        limit = max(1, min(20, int(top_k)))
        hits = await store.search_async(query.strip(), top_k=limit)
        return [{"source": c.source, "text": c.text} for c in hits]

    async def service_add_document(
        self, name: str, content: str, *, overwrite: bool = False
    ) -> dict[str, Any]:
        store = self._store()
        if store is None:
            raise RuntimeError("知识库未启用")
        if not (content or "").strip():
            raise ValueError("文档内容不能为空")
        if overwrite:
            await store.remove_document_async(name)
        path = await store.add_document_async(name, content)
        chunks = int(getattr(store, "chunk_count", 0) or 0)
        await self._publish("knowledge.document_added", name=path.stem, chunks=chunks)
        return {"name": path.stem, "file": path.name, "chunks": chunks}

    async def service_remove_document(self, name: str) -> bool:
        store = self._store()
        if store is None:
            return False
        ok = bool(await store.remove_document_async(name))
        if ok:
            chunks = int(getattr(store, "chunk_count", 0) or 0)
            await self._publish("knowledge.document_removed", name=name.strip(), chunks=chunks)
        return ok

    async def service_list_documents(self) -> list[dict[str, Any]]:
        store = self._store()
        if store is None:
            return []
        return list(store.list_documents())

    async def service_reload(self) -> int:
        store = self._store()
        if store is None:
            return 0
        chunks = int(await store.reload_async())
        docs = len(store.list_documents())
        await self._publish("knowledge.reloaded", documents=docs, chunks=chunks)
        return chunks

    # ============ Web API ============

    async def _api_status(self, request: Any) -> dict[str, Any]:
        return self.get_status_summary()

    async def _api_list(self, request: Any) -> dict[str, Any]:
        summary = self.get_status_summary()
        store = self._store()
        items = store.list_documents() if store is not None else []
        return {**summary, "items": items}

    def _resolve_doc_path(self, store: Any, raw_name: str) -> Path | None:
        """安全解析文档路径（拦截路径穿越，仅允许根目录下的 .txt/.md）"""
        name = (raw_name or "").strip()
        if not name or "/" in name or "\\" in name or ".." in name or "\x00" in name:
            return None
        if not _DOC_NAME_RE.fullmatch(name):
            return None
        root = Path(store.root).resolve()
        candidates = (
            [root / name]
            if name.lower().endswith(_SUPPORTED_SUFFIXES)
            else [root / f"{name}{suffix}" for suffix in _SUPPORTED_SUFFIXES]
        )
        for cand in candidates:
            try:
                resolved = cand.resolve()
            except OSError:
                continue
            if not resolved.is_relative_to(root):
                continue
            if resolved.suffix.lower() not in _SUPPORTED_SUFFIXES:
                continue
            if resolved.is_file():
                return resolved
        return None

    async def _api_doc(self, request: Any) -> Any:
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        raw_name = (request.query_params.get("name") or "").strip()
        if (
            not raw_name
            or "/" in raw_name
            or "\\" in raw_name
            or ".." in raw_name
            or "\x00" in raw_name
        ):
            return ({"detail": "非法的文档名"}, 400)
        if not _DOC_NAME_RE.fullmatch(raw_name):
            return ({"detail": "非法的文档名"}, 400)
        path = self._resolve_doc_path(store, raw_name)
        if path is None:
            return ({"detail": "文档不存在"}, 404)
        content = await asyncio.to_thread(path.read_text, encoding="utf-8")
        return {"name": path.stem, "file": path.name, "content": content}

    async def _api_add(self, request: Any) -> Any:
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        try:
            body = await request.json()
        except Exception:
            return ({"detail": "请求体必须为 JSON"}, 400)
        if not isinstance(body, dict):
            return ({"detail": "请求体必须为 JSON 对象"}, 400)
        name = str(body.get("name") or "").strip()
        content = str(body.get("content") or "")
        overwrite = bool(body.get("overwrite", False))
        try:
            res = await self.service_add_document(name, content, overwrite=overwrite)
        except ValueError as e:
            return ({"detail": str(e)}, 400)
        except OSError:
            logger.exception(f"Web API 写入知识文档失败: name={name}")
            return ({"detail": "写入文档失败"}, 500)
        return res

    async def _api_delete(self, request: Any) -> Any:
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        try:
            body = await request.json()
        except Exception:
            return ({"detail": "请求体必须为 JSON"}, 400)
        if not isinstance(body, dict):
            return ({"detail": "请求体必须为 JSON 对象"}, 400)
        name = str(body.get("name") or "").strip()
        if not name:
            return ({"detail": "缺少文档名"}, 400)
        ok = await self.service_remove_document(name)
        if not ok:
            return ({"detail": "文档不存在或名称非法"}, 404)
        return {"deleted": True, "name": name, "chunks": int(getattr(store, "chunk_count", 0) or 0)}

    async def _api_search(self, request: Any) -> Any:
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        q = (request.query_params.get("q") or "").strip()
        if not q:
            return {"query": "", "items": []}
        try:
            top_k = max(1, min(20, int(request.query_params.get("top_k") or 5)))
        except (TypeError, ValueError):
            top_k = 5
        items = await self.service_search(q, top_k=top_k)
        return {"query": q, "items": items}

    async def _api_reload(self, request: Any) -> Any:
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        chunks = await self.service_reload()
        docs = len(store.list_documents())
        return {"reloaded": True, "documents": docs, "chunks": chunks}

    # ============ Matcher handler ============

    async def _cmd_kb(self, ctx: MatcherContext) -> str:
        """/kb 子命令分发"""
        store = self._store()
        if store is None:
            return "知识库未启用（请在配置中开启 rag.enabled）。"

        args = ctx.args.strip()
        if not args:
            return "格式: /kb add|list|search|remove|reload ..."

        parts = args.split(maxsplit=1)
        action = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""

        if action == "add":
            return await self._kb_add(store, rest, ctx.user_id)
        if action == "list":
            return self._kb_list(store)
        if action == "search":
            return await self._kb_search(store, rest)
        if action == "remove":
            return await self._kb_remove(store, rest.strip())
        if action == "reload":
            # 异步重建索引（vector 后端 embedding 为 IO 操作，直接 await）
            count = await store.reload_async()
            await self._publish(
                "knowledge.reloaded", documents=len(store.list_documents()), chunks=count
            )
            return f"知识库已重新索引，共 {count} 个分块。"
        return "格式: /kb add|list|search|remove|reload ..."

    async def _kb_add(self, store, rest: str, user_id: int | str) -> str:
        """/kb add <名称> <内容>"""
        parts = rest.split(maxsplit=1)
        if len(parts) < 2:
            return "格式: /kb add <名称> <内容>"
        name, content = parts[0].strip(), parts[1].strip()
        try:
            path = await store.add_document_async(name, content)
        except ValueError as e:
            return f"添加失败：{e}"
        except OSError:
            logger.exception(f"写入知识文件失败: name={name}, user_id={user_id}")
            return "写入知识文件失败，请稍后再试。"
        await self._publish("knowledge.document_added", name=path.stem, chunks=store.chunk_count)
        logger.info(f"知识库新增文档: {path.name}, user_id={user_id}")
        return f"已添加知识文档《{name}》（分块 {store.chunk_count} 个）。"

    def _kb_list(self, store) -> str:
        """/kb list"""
        docs = store.list_documents()
        if not docs:
            return "知识库为空。"
        lines = [f"{d['name']}（{d['chunks']} 块）" for d in docs]
        return f"知识库文档（{len(docs)} 篇）:\n" + "\n".join(lines)

    async def _kb_search(self, store, query: str) -> str:
        """/kb search <关键词>"""
        query = query.strip()
        if not query:
            return "格式: /kb search <关键词>"
        hits = await store.search_async(query)
        if not hits:
            return "未检索到相关知识。"
        lines = []
        for i, chunk in enumerate(hits, 1):
            # 片段截断展示，避免单条回复过长
            text = chunk.text if len(chunk.text) <= 100 else chunk.text[:100] + "..."
            lines.append(f"{i}. [《{chunk.source}》] {text}")
        return "检索结果:\n" + "\n".join(lines)

    async def _kb_remove(self, store, name: str) -> str:
        """/kb remove <名称>"""
        if not name:
            return "格式: /kb remove <名称>"
        if await store.remove_document_async(name):
            await self._publish("knowledge.document_removed", name=name, chunks=store.chunk_count)
            logger.info(f"知识库删除文档: {name}")
            return f"已删除知识文档《{name}》。"
        return f"未找到文档《{name}》。"
