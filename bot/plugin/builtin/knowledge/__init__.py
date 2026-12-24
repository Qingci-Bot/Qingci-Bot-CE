# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置知识库管理插件 - /kb 命令、Web 上传导入与命名空间隔离（RAG）

命令（权限与现有管理员命令体系一致，均为 SUPERUSER）：
- /kb add [--ns <命名空间>] <名称> <内容>   新增知识文档（写入知识库目录并增量索引）
- /kb list [--ns <命名空间>|--all]          列出知识库文档
- /kb search [--ns <命名空间>] <关键词>     检索知识库（调试用，返回命中片段）
- /kb remove [--ns <命名空间>] <名称>       删除知识文档
- /kb namespaces                            列出所有命名空间及统计
- /kb reload                                重新索引知识库目录

rag.enabled 关闭时 knowledge_store 为 None，命令统一提示未启用。
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....llm.tools import ToolRegistry, get_current_chat_context
from ....rag import ALL_NAMESPACES, DEFAULT_NAMESPACE, group_namespace, normalize_namespace
from ....rag.extractors import (
    MAX_UPLOAD_BYTES,
    SUPPORTED_UPLOAD_SUFFIXES,
    extract_text_from_bytes,
    is_pdf_available,
    sanitize_doc_name,
)
from ...base import PluginBase
from ...matcher import MatcherContext, on_command
from ...permission import SUPERUSER
from ...subcommands import with_subcommands

logger = logging.getLogger("qingci-bot.plugin.knowledge")

_SUPPORTED_SUFFIXES = (".txt", ".md")
_DOC_NAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,64}(?:\.(?:txt|md))?$")
_UPLOAD_CHUNK_BYTES = 256 * 1024


def _parse_ns_prefix(rest: str, ctx: MatcherContext | None = None) -> tuple[str | None, str]:
    """从参数头部解析可选的 ``--ns <命名空间>`` 或 ``--all``

    返回 ``(namespace_or_None, remaining_args)``；``--ns current`` 在群聊下解析为 ``group_<id>``。
    """
    text = (rest or "").strip()
    if not text:
        return None, ""
    if text == "--all" or text.startswith("--all "):
        return ALL_NAMESPACES, text[5:].strip()
    if text.startswith("--ns "):
        parts = text.split(maxsplit=2)
        if len(parts) < 2:
            raise ValueError("请在 --ns 后指定命名空间名称")
        raw_ns = parts[1].strip()
        tail = parts[2] if len(parts) > 2 else ""
        if raw_ns == ALL_NAMESPACES:
            return ALL_NAMESPACES, tail
        if raw_ns == "current":
            if ctx is not None and ctx.message_type == "group" and ctx.group_id:
                return group_namespace(ctx.group_id), tail
            return DEFAULT_NAMESPACE, tail
        return normalize_namespace(raw_ns), tail
    return None, text


class KnowledgePlugin(PluginBase):
    """知识库管理插件（Matcher + Tool + WebUI + 上传导入 + 命名空间 + Exports + EventBus）"""

    name = "knowledge"
    category = "工具"
    version = "1.2.0"
    author = "Qingci-Bot CE"
    description = "知识库管理：多格式文件上传导入、BM25/向量混合检索、命名空间隔离与 Web 管理台"

    def __init__(self) -> None:
        super().__init__()
        self._runtime_disabled: bool = False
        self._registered_tools: dict[str, Callable[..., Any]] = {}

    # ============ 运行期状态与绑定 ============

    def _store(self) -> Any:
        bot_store = getattr(self.bot, "knowledge_store", None) if self.bot is not None else None
        return bot_store if bot_store is not None else self.knowledge_store

    def _rag_config(self) -> Any:
        return (
            getattr(getattr(self.bot, "config", None), "rag", None)
            if self.bot is not None
            else None
        )

    def _is_active(self) -> bool:
        if not self.enabled or self._runtime_disabled:
            return False
        if self._store() is None:
            return False
        rag_cfg = self._rag_config()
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
                    "在本地知识库中按关键词或语义检索参考文档片段（自动限定当前会话命名空间）。"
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
        rag_cfg = self._rag_config()
        hybrid_alpha = float(getattr(rag_cfg, "hybrid_alpha", 0.5)) if rag_cfg is not None else 0.5
        include_global = (
            bool(getattr(rag_cfg, "include_global", True)) if rag_cfg is not None else True
        )
        base_meta: dict[str, Any] = {
            "supported_formats": list(SUPPORTED_UPLOAD_SUFFIXES),
            "pdf_available": is_pdf_available(),
            "hybrid_alpha": hybrid_alpha,
            "include_global": include_global,
        }
        if store is None:
            return {
                "enabled": self.enabled,
                "active": False,
                "mode": "disabled",
                "documents": 0,
                "chunks": 0,
                "namespaces": 0,
                "root": "",
                **base_meta,
            }
        try:
            docs = store.list_documents(namespace=ALL_NAMESPACES)
            doc_count = len(docs)
        except TypeError:
            try:
                doc_count = len(store.list_documents())
            except Exception:
                doc_count = 0
        except Exception:
            doc_count = 0
        try:
            ns_count = len(store.list_namespaces()) if hasattr(store, "list_namespaces") else 1
        except Exception:
            ns_count = 1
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
            "namespaces": ns_count,
            "root": str(getattr(store, "root", "") or ""),
            **base_meta,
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
        self.export("list_namespaces", self.service_list_namespaces)
        self.export("import_file", self.service_import_file)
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
                    "add [--ns <命名空间>] <名称> <内容>": "添加一篇知识文档",
                    "list [--ns <命名空间>|--all]": "列出已收录文档",
                    "search [--ns <命名空间>] <关键词>": "检索知识库",
                    "remove [--ns <命名空间>] <名称>": "删除指定文档",
                    "namespaces": "列出所有命名空间及统计",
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
        self.register_api("namespaces", self._api_namespaces, description="列出所有命名空间")
        self.register_api("list", self._api_list, description="列出知识库文档")
        self.register_api("doc", self._api_doc, description="读取单篇文档原文")
        self.register_api("add", self._api_add, methods=["POST"], description="新增或覆盖知识文档")
        self.register_api(
            "upload", self._api_upload, methods=["POST"], description="上传多格式文件导入知识库"
        )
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
        """LLM 可调用的知识库检索工具（按当前会话自动隔离命名空间）"""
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

        chat_ctx = get_current_chat_context()
        rag_cfg = self._rag_config()
        include_global = (
            bool(getattr(rag_cfg, "include_global", True)) if rag_cfg is not None else True
        )
        target_ns = DEFAULT_NAMESPACE
        if (
            chat_ctx is not None
            and chat_ctx.message_type == "group"
            and chat_ctx.group_id is not None
            and str(chat_ctx.group_id).strip() not in ("", "0")
        ):
            target_ns = group_namespace(chat_ctx.group_id)

        try:
            hits = await store.search_async(
                q, top_k=limit, namespace=target_ns, include_global=include_global
            )
        except TypeError:
            hits = await store.search_async(q, top_k=limit)
        if not hits:
            return "知识库中未检索到与该问题相关的内容。"
        lines = [f"{i}. [《{c.source}》] {c.text}" for i, c in enumerate(hits, 1)]
        return "\n".join(lines)

    # ============ 跨插件导出服务（exports） ============

    async def service_search(
        self,
        query: str,
        top_k: int = 3,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        store = self._store()
        if store is None or not (query or "").strip():
            return []
        limit = max(1, min(20, int(top_k)))
        q = query.strip()
        if hasattr(store, "search_with_scores_async"):
            scored = await store.search_with_scores_async(
                q, top_k=limit, namespace=namespace, include_global=include_global
            )
            return [
                {
                    "source": c.source,
                    "text": c.text,
                    "namespace": getattr(c, "namespace", DEFAULT_NAMESPACE),
                    "score": round(float(score), 4),
                }
                for c, score in scored
            ]
        hits = await store.search_async(q, top_k=limit)
        return [
            {
                "source": c.source,
                "text": c.text,
                "namespace": getattr(c, "namespace", DEFAULT_NAMESPACE),
            }
            for c in hits
        ]

    async def service_add_document(
        self,
        name: str,
        content: str,
        *,
        overwrite: bool = False,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> dict[str, Any]:
        store = self._store()
        if store is None:
            raise RuntimeError("知识库未启用")
        ns = normalize_namespace(namespace)
        if not (content or "").strip():
            raise ValueError("文档内容不能为空")
        if overwrite:
            await store.remove_document_async(name, namespace=ns)
        path = await store.add_document_async(name, content, namespace=ns, suffix=suffix)
        chunks = int(getattr(store, "chunk_count", 0) or 0)
        await self._publish("knowledge.document_added", name=path.stem, namespace=ns, chunks=chunks)
        return {"name": path.stem, "file": path.name, "namespace": ns, "chunks": chunks}

    async def service_import_file(
        self,
        filename: str,
        data: bytes,
        *,
        name: str | None = None,
        namespace: str = DEFAULT_NAMESPACE,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        store = self._store()
        if store is None:
            raise RuntimeError("知识库未启用")
        ns = normalize_namespace(namespace)
        text, fmt = await asyncio.to_thread(extract_text_from_bytes, filename, data)
        doc_name = sanitize_doc_name(name or filename)
        if not doc_name or not _DOC_NAME_RE.fullmatch(doc_name):
            raise ValueError("非法的文档名")
        src_suffix = Path(filename or "").suffix.lower()
        target_suffix = ".md" if src_suffix in (".md", ".markdown") else ".txt"
        if overwrite:
            await store.remove_document_async(doc_name, namespace=ns)
        path = await store.add_document_async(doc_name, text, namespace=ns, suffix=target_suffix)
        chunks = int(getattr(store, "chunk_count", 0) or 0)
        await self._publish(
            "knowledge.document_added",
            name=path.stem,
            namespace=ns,
            format=fmt,
            chunks=chunks,
        )
        return {
            "name": path.stem,
            "file": path.name,
            "namespace": ns,
            "format": fmt,
            "chars": len(text),
            "chunks": chunks,
        }

    async def service_remove_document(
        self, name: str, *, namespace: str = DEFAULT_NAMESPACE
    ) -> bool:
        store = self._store()
        if store is None:
            return False
        ns = normalize_namespace(namespace)
        ok = bool(await store.remove_document_async(name, namespace=ns))
        if ok:
            chunks = int(getattr(store, "chunk_count", 0) or 0)
            await self._publish(
                "knowledge.document_removed", name=name.strip(), namespace=ns, chunks=chunks
            )
        return ok

    async def service_list_documents(self, *, namespace: str | None = None) -> list[dict[str, Any]]:
        store = self._store()
        if store is None:
            return []
        try:
            return list(store.list_documents(namespace=namespace))
        except TypeError:
            return list(store.list_documents())

    async def service_list_namespaces(self) -> list[dict[str, Any]]:
        store = self._store()
        if store is None:
            return []
        if hasattr(store, "list_namespaces"):
            return list(store.list_namespaces())
        docs = store.list_documents()
        return [
            {
                "name": DEFAULT_NAMESPACE,
                "documents": len(docs),
                "chunks": int(getattr(store, "chunk_count", 0) or 0),
            }
        ]

    async def service_reload(self) -> int:
        store = self._store()
        if store is None:
            return 0
        chunks = int(await store.reload_async())
        docs = len(await self.service_list_documents(namespace=ALL_NAMESPACES))
        await self._publish("knowledge.reloaded", documents=docs, chunks=chunks)
        return chunks

    # ============ Web API ============

    async def _api_status(self, request: Any) -> dict[str, Any]:
        return self.get_status_summary()

    async def _api_namespaces(self, request: Any) -> dict[str, Any]:
        return {"items": await self.service_list_namespaces()}

    async def _api_list(self, request: Any) -> Any:
        summary = self.get_status_summary()
        store = self._store()
        raw_ns = (request.query_params.get("namespace") or DEFAULT_NAMESPACE).strip()
        if raw_ns == ALL_NAMESPACES:
            ns_param = ALL_NAMESPACES
        else:
            try:
                ns_param = normalize_namespace(raw_ns)
            except ValueError as e:
                return ({"detail": str(e)}, 400)
        items = await self.service_list_documents(namespace=ns_param) if store is not None else []
        namespaces = await self.service_list_namespaces() if store is not None else []
        return {**summary, "namespace": ns_param, "namespaces": namespaces, "items": items}

    def _resolve_doc_path(
        self, store: Any, raw_name: str, *, namespace: str = DEFAULT_NAMESPACE
    ) -> Path | None:
        """安全解析文档路径（拦截路径穿越，仅允许命名空间目录下的 .txt/.md）"""
        if hasattr(store, "resolve_document_path"):
            resolved = store.resolve_document_path(raw_name, namespace=namespace)
            return Path(resolved) if resolved is not None else None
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
                resolved_cand = cand.resolve()
            except OSError:
                continue
            if not resolved_cand.is_relative_to(root):
                continue
            if resolved_cand.suffix.lower() not in _SUPPORTED_SUFFIXES:
                continue
            if resolved_cand.is_file():
                return resolved_cand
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
        raw_ns = (request.query_params.get("namespace") or DEFAULT_NAMESPACE).strip()
        try:
            ns = normalize_namespace(raw_ns)
        except ValueError as e:
            return ({"detail": str(e)}, 400)
        path = self._resolve_doc_path(store, raw_name, namespace=ns)
        if path is None:
            return ({"detail": "文档不存在"}, 404)
        content = await asyncio.to_thread(path.read_text, encoding="utf-8")
        return {"name": path.stem, "file": path.name, "namespace": ns, "content": content}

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
        raw_ns = str(body.get("namespace") or DEFAULT_NAMESPACE).strip()
        try:
            res = await self.service_add_document(
                name, content, overwrite=overwrite, namespace=raw_ns
            )
        except ValueError as e:
            return ({"detail": str(e)}, 400)
        except OSError:
            logger.exception(f"Web API 写入知识文档失败: name={name}")
            return ({"detail": "写入文档失败"}, 500)
        return res

    async def _api_upload(self, request: Any) -> Any:
        """POST /upload：multipart/form-data 上传多格式文件导入知识库"""
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        try:
            form = await request.form()
        except Exception:
            return ({"detail": "请求体必须为 multipart/form-data"}, 400)

        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            return ({"detail": "缺少上传文件字段 file"}, 400)

        filename = str(getattr(upload, "filename", "") or "").strip()
        if not filename:
            return ({"detail": "上传文件名不能为空"}, 400)

        raw_ns = str(form.get("namespace") or DEFAULT_NAMESPACE).strip()
        try:
            ns = normalize_namespace(raw_ns)
        except ValueError as e:
            return ({"detail": str(e)}, 400)

        custom_name = str(form.get("name") or "").strip() or None
        raw_overwrite = str(form.get("overwrite") or "").strip().lower()
        overwrite = raw_overwrite in ("1", "true", "yes", "on")

        # 分块限流读取，避免超大文件耗尽内存
        chunks: list[bytes] = []
        total = 0
        try:
            while True:
                piece = await upload.read(_UPLOAD_CHUNK_BYTES)
                if not piece:
                    break
                total += len(piece)
                if total > MAX_UPLOAD_BYTES:
                    limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
                    return ({"detail": f"文件大小超过上限（最大 {limit_mb}MB）"}, 413)
                chunks.append(piece)
        finally:
            close_fn = getattr(upload, "close", None)
            if callable(close_fn):
                res = close_fn()
                if asyncio.iscoroutine(res):
                    await res

        data = b"".join(chunks)
        try:
            return await self.service_import_file(
                filename, data, name=custom_name, namespace=ns, overwrite=overwrite
            )
        except ValueError as e:
            return ({"detail": str(e)}, 400)
        except OSError:
            logger.exception(f"Web API 上传导入知识文档失败: filename={filename}")
            return ({"detail": "写入文档失败"}, 500)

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
        raw_ns = str(body.get("namespace") or DEFAULT_NAMESPACE).strip()
        try:
            ns = normalize_namespace(raw_ns)
        except ValueError as e:
            return ({"detail": str(e)}, 400)
        ok = await self.service_remove_document(name, namespace=ns)
        if not ok:
            return ({"detail": "文档不存在或名称非法"}, 404)
        return {
            "deleted": True,
            "name": name,
            "namespace": ns,
            "chunks": int(getattr(store, "chunk_count", 0) or 0),
        }

    async def _api_search(self, request: Any) -> Any:
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        q = (request.query_params.get("q") or "").strip()
        raw_ns = (request.query_params.get("namespace") or DEFAULT_NAMESPACE).strip()
        if raw_ns == ALL_NAMESPACES:
            ns_param = ALL_NAMESPACES
        else:
            try:
                ns_param = normalize_namespace(raw_ns)
            except ValueError as e:
                return ({"detail": str(e)}, 400)
        raw_inc = (request.query_params.get("include_global") or "true").strip().lower()
        include_global = raw_inc not in ("0", "false", "no", "off")
        if not q:
            return {"query": "", "namespace": ns_param, "items": []}
        try:
            top_k = max(1, min(20, int(request.query_params.get("top_k") or 5)))
        except (TypeError, ValueError):
            top_k = 5
        items = await self.service_search(
            q, top_k=top_k, namespace=ns_param, include_global=include_global
        )
        return {"query": q, "namespace": ns_param, "items": items}

    async def _api_reload(self, request: Any) -> Any:
        store = self._store()
        if store is None:
            return ({"detail": "知识库未启用"}, 503)
        chunks = await self.service_reload()
        docs = len(await self.service_list_documents(namespace=ALL_NAMESPACES))
        return {"reloaded": True, "documents": docs, "chunks": chunks}

    # ============ Matcher handler ============

    async def _cmd_kb(self, ctx: MatcherContext) -> str:
        """/kb 子命令分发"""
        store = self._store()
        if store is None:
            return "知识库未启用（请在配置中开启 rag.enabled）。"

        args = ctx.args.strip()
        if not args:
            return "格式: /kb add|list|search|remove|namespaces|reload ..."

        parts = args.split(maxsplit=1)
        action = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""

        try:
            if action == "add":
                return await self._kb_add(store, rest, ctx)
            if action == "list":
                return self._kb_list(store, rest, ctx)
            if action == "search":
                return await self._kb_search(store, rest, ctx)
            if action == "remove":
                return await self._kb_remove(store, rest, ctx)
            if action in ("namespaces", "ns"):
                return self._kb_namespaces(store)
            if action == "reload":
                count = await store.reload_async()
                docs = await self.service_list_documents(namespace=ALL_NAMESPACES)
                await self._publish("knowledge.reloaded", documents=len(docs), chunks=count)
                return f"知识库已重新索引，共 {count} 个分块。"
        except ValueError as e:
            return f"参数错误：{e}"
        return "格式: /kb add|list|search|remove|namespaces|reload ..."

    async def _kb_add(self, store: Any, rest: str, ctx: MatcherContext) -> str:
        """/kb add [--ns <命名空间>] <名称> <内容>"""
        parsed_ns, body = _parse_ns_prefix(rest, ctx)
        if parsed_ns == ALL_NAMESPACES:
            return "添加文档不能使用通配命名空间 *。"
        ns = parsed_ns or DEFAULT_NAMESPACE
        parts = body.split(maxsplit=1)
        if len(parts) < 2:
            return "格式: /kb add [--ns <命名空间>] <名称> <内容>"
        name, content = parts[0].strip(), parts[1].strip()
        try:
            path = await store.add_document_async(name, content, namespace=ns)
        except ValueError as e:
            return f"添加失败：{e}"
        except OSError:
            logger.exception(f"写入知识文件失败: name={name}, ns={ns}, user_id={ctx.user_id}")
            return "写入知识文件失败，请稍后再试。"
        await self._publish(
            "knowledge.document_added", name=path.stem, namespace=ns, chunks=store.chunk_count
        )
        logger.info(f"知识库新增文档: {ns}/{path.name}, user_id={ctx.user_id}")
        suffix = (
            f"（命名空间 {ns}，总分块 {store.chunk_count} 个）"
            if ns != DEFAULT_NAMESPACE
            else f"（分块 {store.chunk_count} 个）"
        )
        return f"已添加知识文档《{name}》{suffix}。"

    def _kb_list(self, store: Any, rest: str, ctx: MatcherContext) -> str:
        """/kb list [--ns <命名空间>|--all]"""
        parsed_ns, _ = _parse_ns_prefix(rest, ctx)
        ns_param = parsed_ns or DEFAULT_NAMESPACE
        docs = store.list_documents(namespace=ns_param)
        if not docs:
            return "知识库为空。"
        if ns_param == ALL_NAMESPACES:
            lines = [
                f"[{d.get('namespace', DEFAULT_NAMESPACE)}] {d['name']}（{d['chunks']} 块）"
                for d in docs
            ]
            return f"全部知识库文档（{len(docs)} 篇）:\n" + "\n".join(lines)
        lines = [f"{d['name']}（{d['chunks']} 块）" for d in docs]
        label = (
            f"知识库文档（{ns_param}，{len(docs)} 篇）"
            if ns_param != DEFAULT_NAMESPACE
            else f"知识库文档（{len(docs)} 篇）"
        )
        return f"{label}:\n" + "\n".join(lines)

    def _kb_namespaces(self, store: Any) -> str:
        """/kb namespaces"""
        items = store.list_namespaces() if hasattr(store, "list_namespaces") else []
        if not items:
            return "当前无命名空间。"
        lines = [
            f"- {item['name']}：{item['documents']} 篇文档，{item['chunks']} 块" for item in items
        ]
        return f"知识库命名空间（{len(items)} 个）:\n" + "\n".join(lines)

    async def _kb_search(self, store: Any, rest: str, ctx: MatcherContext) -> str:
        """/kb search [--ns <命名空间>] <关键词>"""
        parsed_ns, query = _parse_ns_prefix(rest, ctx)
        query = query.strip()
        if not query:
            return "格式: /kb search [--ns <命名空间>] <关键词>"
        ns_param = parsed_ns or DEFAULT_NAMESPACE
        rag_cfg = self._rag_config()
        include_global = (
            bool(getattr(rag_cfg, "include_global", True)) if rag_cfg is not None else True
        )
        hits = await store.search_async(query, namespace=ns_param, include_global=include_global)
        if not hits:
            return "未检索到相关知识。"
        lines = []
        for i, chunk in enumerate(hits, 1):
            text = chunk.text if len(chunk.text) <= 100 else chunk.text[:100] + "..."
            ns_tag = getattr(chunk, "namespace", DEFAULT_NAMESPACE)
            prefix = f"[{ns_tag}] " if ns_tag != DEFAULT_NAMESPACE else ""
            lines.append(f"{i}. {prefix}[《{chunk.source}》] {text}")
        return "检索结果:\n" + "\n".join(lines)

    async def _kb_remove(self, store: Any, rest: str, ctx: MatcherContext) -> str:
        """/kb remove [--ns <命名空间>] <名称>"""
        parsed_ns, name = _parse_ns_prefix(rest, ctx)
        if parsed_ns == ALL_NAMESPACES:
            return "删除文档不能使用通配命名空间 *。"
        name = name.strip()
        if not name:
            return "格式: /kb remove [--ns <命名空间>] <名称>"
        ns = parsed_ns or DEFAULT_NAMESPACE
        if await store.remove_document_async(name, namespace=ns):
            await self._publish(
                "knowledge.document_removed", name=name, namespace=ns, chunks=store.chunk_count
            )
            logger.info(f"知识库删除文档: {ns}/{name}")
            return f"已删除知识文档《{name}》。"
        return f"未找到文档《{name}》。"
