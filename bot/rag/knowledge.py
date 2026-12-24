# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""知识库 - 支持 BM25 关键词检索、LanceDB 向量检索、RRF 混合检索与命名空间隔离

设计要点：
- keyword 模式：纯 Python BM25 关键词打分，无外部依赖，适合小规模文档
- vector 模式：LanceDB 持久化向量存储 + litellm embedding，语义匹配更精准
- hybrid 模式：BM25 + 向量并发检索 + 加权 Reciprocal Rank Fusion（RRF），
  向量异常或为空时自动降级 BM25
- 命名空间隔离：``global`` 为根目录文档（完全兼容旧版布局），其余命名空间存放在
  ``<root>/namespaces/<ns>/``；群聊可按 ``group_<id>`` 自动隔离，防止跨群泄露
- 三种模式共享同一套文档管理 API（add/remove/list/namespaces/reload）
"""

from __future__ import annotations

import asyncio
import heapq
import logging
import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from ..core.cpu_pool import run_cpu

logger = logging.getLogger("qingci-bot.rag")

DEFAULT_NAMESPACE = "global"
ALL_NAMESPACES = "*"

# ASCII 词（小写英数）与中文连续片段
_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")

# 文档名安全校验：中文/字母/数字/下划线/短横线，最长 64 字符
_NAME_RE = re.compile(r"[\w\u4e00-\u9fff-]{1,64}")
# 命名空间安全校验：仅允许 ASCII 字母/数字/下划线/短横线，最长 64 字符
_NAMESPACE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_GROUP_CLEAN_RE = re.compile(r"[^A-Za-z0-9_-]+")


def tokenize(text: str) -> list[str]:
    """轻量分词：ASCII 词原样保留，中文按二元组切分"""
    tokens = _WORD_RE.findall(text.lower())
    for run in _CJK_RUN_RE.findall(text):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def normalize_namespace(namespace: str | None) -> str:
    """规范化并校验命名空间名（``None``/空/``global``/``default`` 统一为 ``global``）"""
    if namespace is None:
        return DEFAULT_NAMESPACE
    ns = str(namespace).strip()
    if not ns or ns in (DEFAULT_NAMESPACE, "default"):
        return DEFAULT_NAMESPACE
    if not _NAMESPACE_RE.fullmatch(ns):
        raise ValueError("命名空间仅支持字母、数字、下划线和短横线，长度 1-64")
    return ns


def group_namespace(group_id: int | str | None) -> str:
    """将群组 ID 映射为安全的命名空间名（空或 ``0`` 回退 ``global``）"""
    if group_id is None:
        return DEFAULT_NAMESPACE
    raw = str(group_id).strip()
    if not raw or raw == "0":
        return DEFAULT_NAMESPACE
    cleaned = _GROUP_CLEAN_RE.sub("_", raw).strip("_")[:58]
    if not cleaned:
        return DEFAULT_NAMESPACE
    return f"group_{cleaned}"


def _namespace_dir(root: Path, namespace: str) -> Path:
    ns = normalize_namespace(namespace)
    if ns == DEFAULT_NAMESPACE:
        return root
    return root / "namespaces" / ns


def _allowed_namespaces(namespace: str | None, include_global: bool) -> set[str] | None:
    """解析检索允许的命名空间集合（``"*"`` 返回 ``None`` 表示不限）"""
    if namespace is not None and str(namespace).strip() == ALL_NAMESPACES:
        return None
    ns = normalize_namespace(namespace)
    if ns == DEFAULT_NAMESPACE:
        return {DEFAULT_NAMESPACE}
    if include_global:
        return {ns, DEFAULT_NAMESPACE}
    return {ns}


def _safe_suffix(suffix: str) -> str:
    suf = (suffix or ".txt").strip().lower()
    if not suf.startswith("."):
        suf = f".{suf}"
    if suf not in (".txt", ".md"):
        raise ValueError(f"不支持的知识库存储扩展名: {suf}")
    return suf


def _format_reference(hits: list[KnowledgeChunk], max_chars: int) -> str:
    if not hits or max_chars <= 0:
        return ""
    parts: list[str] = []
    total = 0
    for chunk in hits:
        header = f"[来源《{chunk.source}》]"
        need = len(header) + len(chunk.text) + 1
        if total + need > max_chars:
            remaining = max_chars - total - len(header) - 4
            if remaining >= 40:
                parts.append(header + chunk.text[:remaining] + "...")
            break
        parts.append(header + chunk.text)
        total += need
    return "\n".join(parts)


@dataclass
class KnowledgeChunk:
    """知识库分块"""

    source: str  # 来源文档名（不含扩展名）
    text: str  # 分块原文
    tf: Counter = field(default_factory=Counter)  # 词频（keyword/BM25 检索打分用）
    namespace: str = DEFAULT_NAMESPACE  # 所属命名空间


class KeywordKnowledgeStore:
    """基于纯 Python BM25 的轻量知识库（无外部依赖）"""

    SUPPORTED_SUFFIXES = {".txt", ".md"}

    def __init__(
        self,
        root: Path,
        chunk_size: int = 400,
        chunk_overlap: int = 50,
        top_k: int = 3,
        bm25_k1: float = 1.5,
        bm25_b: float = 0.75,
    ):
        self._root = Path(root)
        self._chunk_size = max(50, chunk_size)
        self._chunk_overlap = max(0, min(chunk_overlap, self._chunk_size // 2))
        self._top_k = max(1, top_k)
        self._bm25_k1 = bm25_k1
        self._bm25_b = bm25_b
        self._chunks: list[KnowledgeChunk] = []
        self._df: Counter[str] = Counter()
        self._avg_len: float = 0.0
        self.reload()

    @property
    def root(self) -> Path:
        return self._root

    @property
    def chunk_count(self) -> int:
        return len(self._chunks)

    # ============ 索引 ============

    def _rebuild_bm25_stats(self) -> None:
        """基于当前 ``_chunks`` 只读重算 BM25 文档频率与平均长度（不替换 chunk 对象）"""
        df: Counter[str] = Counter()
        total_len = 0
        for chunk in self._chunks:
            total_len += sum(chunk.tf.values())
            for term in chunk.tf:
                df[term] += 1
        self._df = df
        self._avg_len = (total_len / len(self._chunks)) if self._chunks else 0.0

    def _iter_all_files(self) -> list[tuple[str, Path]]:
        """遍历根目录（global）与 namespaces/<ns>/ 下的全部支持文档"""
        found: list[tuple[str, Path]] = []
        if not self._root.exists():
            return found
        for path in sorted(self._root.iterdir()):
            if path.is_file() and path.suffix.lower() in self.SUPPORTED_SUFFIXES:
                found.append((DEFAULT_NAMESPACE, path))
        ns_root = self._root / "namespaces"
        if ns_root.is_dir():
            for child in sorted(ns_root.iterdir()):
                if not child.is_dir():
                    continue
                try:
                    ns = normalize_namespace(child.name)
                except ValueError:
                    logger.warning(f"跳过非法命名空间目录: {child.name}")
                    continue
                if ns == DEFAULT_NAMESPACE:
                    continue
                for path in sorted(child.iterdir()):
                    if path.is_file() and path.suffix.lower() in self.SUPPORTED_SUFFIXES:
                        found.append((ns, path))
        return found

    def _index_file(self, path: Path, namespace: str = DEFAULT_NAMESPACE) -> list[KnowledgeChunk]:
        """索引单个文档文件，返回其分块列表（供全量/增量索引复用）"""
        chunks: list[KnowledgeChunk] = []
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            logger.exception(f"读取知识文件失败: {path.name}")
            return chunks
        source = path.stem
        for piece in self._chunk_text(text):
            chunks.append(
                KnowledgeChunk(
                    source=source,
                    text=piece,
                    tf=Counter(tokenize(piece)),
                    namespace=namespace,
                )
            )
        return chunks

    def reload(self) -> int:
        """（重新）索引知识库目录下所有命名空间文档，返回分块总数"""
        chunks: list[KnowledgeChunk] = []
        for ns, path in self._iter_all_files():
            chunks.extend(self._index_file(path, namespace=ns))
        self._chunks = chunks
        self._rebuild_bm25_stats()
        logger.info(
            f"知识库索引完成: 目录={self._root}, "
            f"文档 {len(self.list_documents(namespace=ALL_NAMESPACES))} 篇, "
            f"命名空间 {len(self.list_namespaces())} 个, 分块 {len(chunks)} 个"
        )
        return len(chunks)

    def _chunk_text(self, text: str) -> list[str]:
        """按固定窗口切分文本，相邻分块保留重叠"""
        text = text.strip()
        if not text:
            return []
        step = self._chunk_size - self._chunk_overlap
        pieces: list[str] = []
        for start in range(0, len(text), step):
            piece = text[start : start + self._chunk_size].strip()
            if piece:
                pieces.append(piece)
            if start + self._chunk_size >= len(text):
                break
        return pieces

    # ============ 检索（BM25） ============

    def search_with_scores(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[tuple[KnowledgeChunk, float]]:
        """BM25 关键词检索：返回按得分降序的 ``[(chunk, score), ...]``"""
        q_tokens = tokenize(query)
        if not q_tokens or not self._chunks:
            return []
        allowed = _allowed_namespaces(namespace, include_global)
        limit = max(1, top_k or self._top_k)

        total_docs = len(self._chunks)
        avg_len = self._avg_len if self._avg_len > 0 else 1.0
        k1 = self._bm25_k1
        b = self._bm25_b
        q_counts = Counter(q_tokens)

        scored: list[tuple[float, int, KnowledgeChunk]] = []
        for idx, chunk in enumerate(self._chunks):
            if allowed is not None and chunk.namespace not in allowed:
                continue
            doc_len = sum(chunk.tf.values())
            if doc_len <= 0:
                continue
            norm = k1 * (1.0 - b + b * (doc_len / avg_len))
            score = 0.0
            for term, q_tf in q_counts.items():
                freq = chunk.tf.get(term, 0)
                if freq <= 0:
                    continue
                df = self._df.get(term, 0)
                idf = math.log(1.0 + (total_docs - df + 0.5) / (df + 0.5))
                tf_norm = (freq * (k1 + 1.0)) / (freq + norm)
                score += idf * tf_norm * q_tf
            if score > 0.0:
                scored.append((score, -idx, chunk))

        if not scored:
            return []
        top = heapq.nlargest(limit, scored, key=lambda item: (item[0], item[1]))
        return [(chunk, score) for score, _, chunk in top]

    def search(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[KnowledgeChunk]:
        """BM25 关键词检索：返回得分最高的 top_k 个分块（无命中返回空列表）"""
        return [
            chunk
            for chunk, _ in self.search_with_scores(
                query, top_k, namespace=namespace, include_global=include_global
            )
        ]

    def build_reference(
        self,
        query: str,
        max_chars: int,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> str:
        """构造注入 system_prompt 的参考资料文本（无命中返回 ""）"""
        hits = self.search(query, namespace=namespace, include_global=include_global)
        return _format_reference(hits, max_chars)

    # ============ 文档与命名空间管理 ============

    def add_document(
        self,
        name: str,
        content: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> Path:
        """新增文档（写入对应命名空间目录后增量索引，不重建其余文档）

        Raises:
            ValueError: 文档名/命名空间/扩展名非法、文档已存在或内容为空
        """
        ns = normalize_namespace(namespace)
        safe = self._safe_name(name)
        if not safe:
            raise ValueError("文档名仅支持中文/字母/数字/下划线/短横线，长度 1-64")
        if not content.strip():
            raise ValueError("文档内容不能为空")
        ext = _safe_suffix(suffix)
        target_dir = _namespace_dir(self._root, ns)
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"{safe}{ext}"
        # 同一命名空间下按文档 stem 查重（防止同时存在 foo.txt 与 foo.md）
        for existing_ext in self.SUPPORTED_SUFFIXES:
            cand = target_dir / f"{safe}{existing_ext}"
            if cand.exists():
                raise ValueError(f"文档已存在: {safe}")
        path.write_text(content.strip(), encoding="utf-8")
        # 增量索引：仅追加新文档的分块并重算 BM25 词频统计，不触碰其余 chunk 对象
        self._chunks.extend(self._index_file(path, namespace=ns))
        self._rebuild_bm25_stats()
        return path

    def remove_document(
        self,
        name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> bool:
        """删除指定命名空间下的文档并增量更新索引，返回是否删除成功"""
        try:
            ns = normalize_namespace(namespace)
        except ValueError:
            logger.warning(f"拒绝非法命名空间删除请求: {namespace!r}")
            return False
        path = self.resolve_document_path(name, namespace=ns)
        if path is None:
            return False
        path.unlink()
        # 增量索引：仅剔除目标命名空间下该文档的分块，保留其余分块对象身份
        self._chunks = [
            c for c in self._chunks if not (c.namespace == ns and c.source == path.stem)
        ]
        self._rebuild_bm25_stats()
        return True

    def resolve_document_path(
        self,
        raw_name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> Path | None:
        """安全解析指定命名空间下的文档路径（拦截路径穿越，仅允许 .txt/.md）"""
        try:
            ns = normalize_namespace(namespace)
        except ValueError:
            return None
        name = (raw_name or "").strip()
        if not name or "/" in name or "\\" in name or ".." in name or "\x00" in name:
            return None
        has_ext = name.lower().endswith(tuple(self.SUPPORTED_SUFFIXES))
        stem = name.rsplit(".", 1)[0] if has_ext else name
        if not self._safe_name(stem):
            return None
        target_dir = _namespace_dir(self._root, ns)
        if not target_dir.exists():
            return None
        root_resolved = target_dir.resolve()
        candidates = (
            [target_dir / name]
            if has_ext
            else [target_dir / f"{stem}{suffix}" for suffix in sorted(self.SUPPORTED_SUFFIXES)]
        )
        for cand in candidates:
            try:
                resolved = cand.resolve()
            except OSError:
                continue
            if not resolved.is_relative_to(root_resolved):
                logger.warning(f"路径穿越拦截: {cand}")
                continue
            if resolved.suffix.lower() not in self.SUPPORTED_SUFFIXES:
                continue
            if resolved.is_file():
                return resolved
        return None

    def list_documents(self, namespace: str | None = None) -> list[dict[str, Any]]:
        """列出知识库文档（默认 ``global``，传 ``"*"`` 列出全部命名空间）"""
        raw_ns = DEFAULT_NAMESPACE if namespace is None else str(namespace).strip()
        list_all = raw_ns == ALL_NAMESPACES
        target_ns = None if list_all else normalize_namespace(raw_ns)

        docs: dict[tuple[str, str], int] = {}
        for chunk in self._chunks:
            if target_ns is not None and chunk.namespace != target_ns:
                continue
            key = (chunk.namespace, chunk.source)
            docs[key] = docs.get(key, 0) + 1
        for ns, path in self._iter_all_files():
            if target_ns is not None and ns != target_ns:
                continue
            docs.setdefault((ns, path.stem), 0)
        return [
            {"name": name, "chunks": count, "namespace": ns}
            for (ns, name), count in sorted(docs.items(), key=lambda item: (item[0][0], item[0][1]))
        ]

    def list_namespaces(self) -> list[dict[str, Any]]:
        """汇总所有命名空间及各自文档数/分块数（始终包含 ``global``）"""
        summary: dict[str, dict[str, int]] = {
            DEFAULT_NAMESPACE: {"documents": 0, "chunks": 0},
        }
        seen_docs: set[tuple[str, str]] = set()
        for chunk in self._chunks:
            entry = summary.setdefault(chunk.namespace, {"documents": 0, "chunks": 0})
            entry["chunks"] += 1
            doc_key = (chunk.namespace, chunk.source)
            if doc_key not in seen_docs:
                seen_docs.add(doc_key)
                entry["documents"] += 1
        for ns, path in self._iter_all_files():
            entry = summary.setdefault(ns, {"documents": 0, "chunks": 0})
            doc_key = (ns, path.stem)
            if doc_key not in seen_docs:
                seen_docs.add(doc_key)
                entry["documents"] += 1
        return [
            {
                "name": ns,
                "documents": counts["documents"],
                "chunks": counts["chunks"],
            }
            for ns, counts in sorted(
                summary.items(),
                key=lambda item: (0 if item[0] == DEFAULT_NAMESPACE else 1, item[0]),
            )
        ]

    @staticmethod
    def _safe_name(name: str) -> str:
        """文档名安全校验（防路径穿越），合法返回原名，否则返回空串"""
        match = _NAME_RE.fullmatch(name.strip())
        return match.group(0) if match else ""


class VectorKnowledgeStore:
    """基于 LanceDB 的向量知识库（语义检索，支持命名空间隔离）

    使用 litellm embedding 将文档分块和查询转为向量，
    LanceDB 持久化存储（嵌入式，无服务端），支持语义相似度检索。
    """

    SUPPORTED_SUFFIXES = {".txt", ".md"}

    def __init__(
        self,
        root: Path,
        chunk_size: int = 400,
        chunk_overlap: int = 50,
        top_k: int = 3,
        embedding_model: str = "text-embedding-3-small",
        embedding_api_url: str = "",
        embedding_api_key: str = "",
        collection_name: str = "qingci_knowledge",
    ):
        self._root = Path(root)
        self._chunk_size = max(50, chunk_size)
        self._chunk_overlap = max(0, min(chunk_overlap, self._chunk_size // 2))
        self._top_k = max(1, top_k)
        self._embedding_model = embedding_model
        self._embedding_api_url = embedding_api_url
        self._embedding_api_key = embedding_api_key
        self._collection_name = collection_name
        self._db_path = self._root / ".lancedb"
        self._db: Any = None
        self._table: Any = None

    @property
    def root(self) -> Path:
        return self._root

    @property
    def chunk_count(self) -> int:
        try:
            tbl = self._get_table()
            return int(tbl.count_rows()) if tbl is not None else 0
        except Exception:
            return 0

    # ============ 文件遍历与路径 ============

    def _iter_all_files(self) -> list[tuple[str, Path]]:
        found: list[tuple[str, Path]] = []
        if not self._root.exists():
            return found
        for path in sorted(self._root.iterdir()):
            if path.is_file() and path.suffix.lower() in self.SUPPORTED_SUFFIXES:
                found.append((DEFAULT_NAMESPACE, path))
        ns_root = self._root / "namespaces"
        if ns_root.is_dir():
            for child in sorted(ns_root.iterdir()):
                if not child.is_dir():
                    continue
                try:
                    ns = normalize_namespace(child.name)
                except ValueError:
                    logger.warning(f"跳过非法命名空间目录: {child.name}")
                    continue
                if ns == DEFAULT_NAMESPACE:
                    continue
                for path in sorted(child.iterdir()):
                    if path.is_file() and path.suffix.lower() in self.SUPPORTED_SUFFIXES:
                        found.append((ns, path))
        return found

    def resolve_document_path(
        self,
        raw_name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> Path | None:
        try:
            ns = normalize_namespace(namespace)
        except ValueError:
            return None
        name = (raw_name or "").strip()
        if not name or "/" in name or "\\" in name or ".." in name or "\x00" in name:
            return None
        has_ext = name.lower().endswith(tuple(self.SUPPORTED_SUFFIXES))
        stem = name.rsplit(".", 1)[0] if has_ext else name
        if not self._safe_name(stem):
            return None
        target_dir = _namespace_dir(self._root, ns)
        if not target_dir.exists():
            return None
        root_resolved = target_dir.resolve()
        candidates = (
            [target_dir / name]
            if has_ext
            else [target_dir / f"{stem}{suffix}" for suffix in sorted(self.SUPPORTED_SUFFIXES)]
        )
        for cand in candidates:
            try:
                resolved = cand.resolve()
            except OSError:
                continue
            if not resolved.is_relative_to(root_resolved):
                continue
            if resolved.suffix.lower() not in self.SUPPORTED_SUFFIXES:
                continue
            if resolved.is_file():
                return resolved
        return None

    # ============ LanceDB 初始化 ============

    def _get_db(self) -> Any:
        """获取 LanceDB 连接（懒加载）"""
        if self._db is None:
            import lancedb

            self._db_path.mkdir(parents=True, exist_ok=True)
            self._db = lancedb.connect(str(self._db_path))
        return self._db

    def _get_table(self) -> Any:
        """获取或创建表"""
        if self._table is None:
            db = self._get_db()
            table_name = self._collection_name
            try:
                self._table = db.open_table(table_name)
            except Exception:
                import pyarrow as pa

                schema = pa.schema(
                    [
                        pa.field("id", pa.string()),
                        pa.field("vector", pa.list_(pa.float32(), list_size=-1)),
                        pa.field("text", pa.string()),
                        pa.field("source", pa.string()),
                        pa.field("namespace", pa.string()),
                    ]
                )
                self._table = db.create_table(table_name, schema=schema)
        return self._table

    @staticmethod
    def _table_has_namespace(tbl: Any) -> bool:
        try:
            schema = tbl.schema
            names = getattr(schema, "names", None)
            if names is not None:
                return "namespace" in names
        except Exception:
            pass
        return False

    # ============ Embedding ============

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        """使用 litellm 将文本列表转为向量"""
        from ..llm.litellm_adapter import _get_litellm

        litellm = _get_litellm()

        kwargs: dict[str, Any] = {"model": self._embedding_model, "input": texts}
        if self._embedding_api_key:
            kwargs["api_key"] = self._embedding_api_key
        if self._embedding_api_url:
            kwargs["api_base"] = self._embedding_api_url

        response = await litellm.aembedding(**kwargs)
        return [d["embedding"] for d in (response.data or [])]

    # ============ 索引 ============

    @staticmethod
    def _escape_sql_literal(value: str) -> str:
        return value.replace("'", "''")

    async def reload(self) -> int:
        """（重新）索引知识库目录下所有命名空间文档，返回分块总数"""
        import pyarrow as pa

        chunks: list[dict[str, str]] = []
        for ns, path in self._iter_all_files():
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                logger.exception(f"读取知识文件失败: {path.name}")
                continue
            for piece in self._chunk_text(text):
                chunks.append(
                    {
                        "id": str(uuid.uuid4()),
                        "text": piece,
                        "source": path.stem,
                        "namespace": ns,
                    }
                )

        if not chunks:
            db = self._get_db()
            table_name = self._collection_name
            try:
                db.drop_table(table_name)
            except Exception:
                pass
            self._table = None
            self._get_table()
            logger.info(f"向量知识库索引完成: 目录={self._root}, 文档 0 篇, 分块 0 个")
            return 0

        texts = [c["text"] for c in chunks]
        try:
            embeddings = await self._embed(texts)
        except Exception as e:
            logger.error(f"向量知识库 embedding 失败: {e}，请检查 embedding_model 与 API 配置")
            return 0

        ids = [c["id"] for c in chunks]
        sources = [c["source"] for c in chunks]
        namespaces = [c["namespace"] for c in chunks]
        table = pa.table(
            {
                "id": pa.array(ids, type=pa.string()),
                "vector": pa.array(embeddings, type=pa.list_(pa.float32())),
                "text": pa.array(texts, type=pa.string()),
                "source": pa.array(sources, type=pa.string()),
                "namespace": pa.array(namespaces, type=pa.string()),
            }
        )

        db = self._get_db()
        table_name = self._collection_name
        # LanceDB OSS 不支持 rename_table，使用 mode="overwrite" 原子覆盖旧表版本
        self._table = db.create_table(table_name, data=table, mode="overwrite")

        doc_count = len(set(zip(namespaces, sources, strict=True)))
        logger.info(
            f"向量知识库索引完成: 目录={self._root}, 文档 {doc_count} 篇, 分块 {len(chunks)} 个"
        )
        return len(chunks)

    async def reindex_document_async(self, path: Path, namespace: str = DEFAULT_NAMESPACE) -> int:
        """仅更新单篇文档的向量（无文件写副作用，供 HybridKnowledgeStore 复用）"""
        import pyarrow as pa

        ns = normalize_namespace(namespace)
        if not path.is_file():
            return 0
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            logger.exception(f"读取知识文件失败: {path.name}")
            return 0
        pieces = self._chunk_text(text)
        source = path.stem
        tbl = self._get_table()
        # 旧表无 namespace 列时直接走全量重建升级 schema
        if not self._table_has_namespace(tbl):
            return await self.reload()

        if not pieces:
            await self.delete_document_vectors_async(source, ns)
            return 0

        embeddings = await self._embed(pieces)
        await self.delete_document_vectors_async(source, ns)
        rows = pa.table(
            {
                "id": pa.array([str(uuid.uuid4()) for _ in pieces], type=pa.string()),
                "vector": pa.array(embeddings, type=pa.list_(pa.float32())),
                "text": pa.array(pieces, type=pa.string()),
                "source": pa.array([source for _ in pieces], type=pa.string()),
                "namespace": pa.array([ns for _ in pieces], type=pa.string()),
            }
        )
        # 若表为空且为 variable-size list，直接 overwrite 重建避免维度 schema 不匹配
        # （LanceDB OSS 不支持 rename_table）
        if int(tbl.count_rows()) == 0:
            db = self._get_db()
            self._table = db.create_table(self._collection_name, data=rows, mode="overwrite")
        else:
            tbl.add(rows)
        return len(pieces)

    async def delete_document_vectors_async(
        self, source: str, namespace: str = DEFAULT_NAMESPACE
    ) -> None:
        """删除向量表中单篇文档的向量记录（无文件删副作用）"""
        ns = normalize_namespace(namespace)
        tbl = self._get_table()
        if tbl is None or int(tbl.count_rows()) == 0:
            return
        safe_src = self._escape_sql_literal(source)
        safe_ns = self._escape_sql_literal(ns)
        try:
            if self._table_has_namespace(tbl):
                tbl.delete(f"source = '{safe_src}' AND namespace = '{safe_ns}'")
            elif ns == DEFAULT_NAMESPACE:
                tbl.delete(f"source = '{safe_src}'")
        except Exception as exc:
            logger.warning(f"删除向量表记录失败: source={source} namespace={ns} err={exc}")

    def reload_sync(self) -> int:
        """同步版 reload（供初始化时使用）"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.reload())
        import concurrent.futures

        future = asyncio.run_coroutine_threadsafe(self.reload(), loop)
        try:
            return future.result(timeout=60)
        except concurrent.futures.TimeoutError:
            logger.error("向量知识库索引超时（60s）")
            return 0

    def _chunk_text(self, text: str) -> list[str]:
        text = text.strip()
        if not text:
            return []
        step = self._chunk_size - self._chunk_overlap
        pieces: list[str] = []
        for start in range(0, len(text), step):
            piece = text[start : start + self._chunk_size].strip()
            if piece:
                pieces.append(piece)
            if start + self._chunk_size >= len(text):
                break
        return pieces

    # ============ 检索 ============

    def search(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[KnowledgeChunk]:
        """向量检索（同步包装，供 build_reference 调用）"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(
                self._search_async(query, top_k, namespace=namespace, include_global=include_global)
            )
        import concurrent.futures

        future = asyncio.run_coroutine_threadsafe(
            self._search_async(query, top_k, namespace=namespace, include_global=include_global),
            loop,
        )
        try:
            return future.result(timeout=30)
        except concurrent.futures.TimeoutError:
            logger.error("向量检索超时（30s）")
            return []

    async def _search_with_scores_async(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[tuple[KnowledgeChunk, float]]:
        """异步向量检索，返回 ``[(chunk, similarity_score), ...]``"""
        limit = max(1, top_k or self._top_k)
        tbl = self._get_table()
        if tbl is None or int(tbl.count_rows()) == 0:
            return []

        allowed = _allowed_namespaces(namespace, include_global)
        has_ns_col = self._table_has_namespace(tbl)
        # 旧表无 namespace 列时，所有历史行视作 global；若只允许非 global 命名空间则直接返回空
        if not has_ns_col and allowed is not None and DEFAULT_NAMESPACE not in allowed:
            return []

        try:
            query_embedding = await self._embed([query])
        except Exception as e:
            logger.error(f"查询 embedding 失败: {e}")
            return []

        try:
            search_builder = tbl.search(query_embedding[0])
            if has_ns_col and allowed is not None:
                ns_expr = ", ".join(f"'{self._escape_sql_literal(ns)}'" for ns in sorted(allowed))
                where_clause = f"namespace IN ({ns_expr})"
                try:
                    search_builder = search_builder.where(where_clause, prefilter=True)
                except TypeError:
                    search_builder = search_builder.where(where_clause)
            results = search_builder.limit(limit if has_ns_col else limit * 3).to_list()
        except Exception as e:
            logger.error(f"LanceDB 检索失败: {e}")
            return []

        hits: list[tuple[KnowledgeChunk, float]] = []
        for row in results:
            row_ns = str(row.get("namespace") or DEFAULT_NAMESPACE)
            if allowed is not None and row_ns not in allowed:
                continue
            raw_dist = row.get("_distance")
            score = (
                1.0 / (1.0 + max(0.0, float(raw_dist)))
                if isinstance(raw_dist, int | float)
                else 0.0
            )
            hits.append(
                (
                    KnowledgeChunk(
                        source=str(row.get("source", "unknown")),
                        text=str(row.get("text", "")),
                        namespace=row_ns,
                    ),
                    score,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    async def _search_async(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[KnowledgeChunk]:
        return [
            chunk
            for chunk, _ in await self._search_with_scores_async(
                query, top_k, namespace=namespace, include_global=include_global
            )
        ]

    def build_reference(
        self,
        query: str,
        max_chars: int,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> str:
        hits = self.search(query, namespace=namespace, include_global=include_global)
        return _format_reference(hits, max_chars)

    # ============ 文档与命名空间管理 ============

    def _write_new_file(
        self, name: str, content: str, *, namespace: str = DEFAULT_NAMESPACE, suffix: str = ".txt"
    ) -> tuple[str, Path]:
        ns = normalize_namespace(namespace)
        safe = self._safe_name(name)
        if not safe:
            raise ValueError("文档名仅支持中文/字母/数字/下划线/短横线，长度 1-64")
        if not content.strip():
            raise ValueError("文档内容不能为空")
        ext = _safe_suffix(suffix)
        target_dir = _namespace_dir(self._root, ns)
        target_dir.mkdir(parents=True, exist_ok=True)
        for existing_ext in self.SUPPORTED_SUFFIXES:
            cand = target_dir / f"{safe}{existing_ext}"
            if cand.exists():
                raise ValueError(f"文档已存在: {safe}")
        path = target_dir / f"{safe}{ext}"
        path.write_text(content.strip(), encoding="utf-8")
        return ns, path

    def add_document(
        self,
        name: str,
        content: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> Path:
        _ns, path = self._write_new_file(name, content, namespace=namespace, suffix=suffix)
        self.reload_sync()
        return path

    async def add_document_async(
        self,
        name: str,
        content: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> Path:
        ns, path = self._write_new_file(name, content, namespace=namespace, suffix=suffix)
        await self.reindex_document_async(path, namespace=ns)
        return path

    def remove_document(
        self,
        name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> bool:
        try:
            ns = normalize_namespace(namespace)
        except ValueError:
            logger.warning(f"拒绝非法命名空间删除请求: {namespace!r}")
            return False
        path = self.resolve_document_path(name, namespace=ns)
        if path is None:
            return False
        path.unlink()
        self.reload_sync()
        return True

    async def remove_document_async(
        self,
        name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> bool:
        try:
            ns = normalize_namespace(namespace)
        except ValueError:
            logger.warning(f"拒绝非法命名空间删除请求: {namespace!r}")
            return False
        path = self.resolve_document_path(name, namespace=ns)
        if path is None:
            return False
        path.unlink()
        await self.delete_document_vectors_async(path.stem, namespace=ns)
        return True

    def list_documents(self, namespace: str | None = None) -> list[dict[str, Any]]:
        raw_ns = DEFAULT_NAMESPACE if namespace is None else str(namespace).strip()
        list_all = raw_ns == ALL_NAMESPACES
        target_ns = None if list_all else normalize_namespace(raw_ns)

        docs: dict[tuple[str, str], int] = {}
        tbl = self._get_table()
        if tbl is not None:
            try:
                rows = tbl.to_pandas()
                has_ns = "namespace" in rows.columns
                for _, row in rows.iterrows():
                    ns = str(row["namespace"] or DEFAULT_NAMESPACE) if has_ns else DEFAULT_NAMESPACE
                    if target_ns is not None and ns != target_ns:
                        continue
                    src = str(row["source"])
                    docs[(ns, src)] = docs.get((ns, src), 0) + 1
            except Exception:
                logger.debug("读取向量表文档列表失败，回退目录扫描", exc_info=True)
        for ns, path in self._iter_all_files():
            if target_ns is not None and ns != target_ns:
                continue
            docs.setdefault((ns, path.stem), 0)
        return [
            {"name": name, "chunks": count, "namespace": ns}
            for (ns, name), count in sorted(docs.items(), key=lambda item: (item[0][0], item[0][1]))
        ]

    def list_namespaces(self) -> list[dict[str, Any]]:
        summary: dict[str, dict[str, int]] = {
            DEFAULT_NAMESPACE: {"documents": 0, "chunks": 0},
        }
        seen_docs: set[tuple[str, str]] = set()
        for doc in self.list_documents(namespace=ALL_NAMESPACES):
            ns = str(doc["namespace"])
            entry = summary.setdefault(ns, {"documents": 0, "chunks": 0})
            entry["chunks"] += int(doc["chunks"])
            doc_key = (ns, str(doc["name"]))
            if doc_key not in seen_docs:
                seen_docs.add(doc_key)
                entry["documents"] += 1
        return [
            {"name": ns, "documents": counts["documents"], "chunks": counts["chunks"]}
            for ns, counts in sorted(
                summary.items(),
                key=lambda item: (0 if item[0] == DEFAULT_NAMESPACE else 1, item[0]),
            )
        ]

    @staticmethod
    def _safe_name(name: str) -> str:
        match = _NAME_RE.fullmatch(name.strip())
        return match.group(0) if match else ""


class HybridKnowledgeStore:
    """BM25 关键词 + LanceDB 向量混合知识库（加权 Reciprocal Rank Fusion）"""

    SUPPORTED_SUFFIXES = {".txt", ".md"}

    def __init__(
        self,
        root: Path,
        chunk_size: int = 400,
        chunk_overlap: int = 50,
        top_k: int = 3,
        embedding_model: str = "text-embedding-3-small",
        embedding_api_url: str = "",
        embedding_api_key: str = "",
        collection_name: str = "qingci_knowledge",
        alpha: float = 0.5,
        rrf_k: int = 60,
    ):
        self._alpha = max(0.0, min(1.0, float(alpha)))
        self._rrf_k = max(1, int(rrf_k))
        self._top_k = max(1, top_k)
        self._keyword = KeywordKnowledgeStore(
            root=root,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            top_k=top_k,
        )
        self._vector = VectorKnowledgeStore(
            root=root,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            top_k=top_k,
            embedding_model=embedding_model,
            embedding_api_url=embedding_api_url,
            embedding_api_key=embedding_api_key,
            collection_name=collection_name,
        )

    @property
    def root(self) -> Path:
        return self._keyword.root

    @property
    def chunk_count(self) -> int:
        # 零 DB / 零 IO 读取内存 BM25 分块计数
        return self._keyword.chunk_count

    def reload(self) -> int:
        kw_count = self._keyword.reload()
        try:
            self._vector.reload_sync()
        except Exception as exc:
            logger.warning(f"混合知识库向量索引刷新失败，继续使用 BM25: {exc}")
        return kw_count

    async def reload_async(self) -> int:
        kw_count = cast(int, await run_cpu(self._keyword.reload))
        try:
            await self._vector.reload()
        except Exception as exc:
            logger.warning(f"混合知识库向量索引刷新失败，继续使用 BM25: {exc}")
        return kw_count

    def _fuse_rrf(
        self,
        kw_hits: list[tuple[KnowledgeChunk, float]],
        vec_hits: list[tuple[KnowledgeChunk, float]],
        limit: int,
    ) -> list[tuple[KnowledgeChunk, float]]:
        if not kw_hits and not vec_hits:
            return []
        if not vec_hits:
            return kw_hits[:limit]
        if not kw_hits:
            return vec_hits[:limit]

        scores: dict[tuple[str, str, str], float] = {}
        chunks: dict[tuple[str, str, str], KnowledgeChunk] = {}
        kw_weight = 1.0 - self._alpha
        vec_weight = self._alpha
        k = self._rrf_k

        for rank, (chunk, _) in enumerate(kw_hits, start=1):
            key = (chunk.namespace, chunk.source, chunk.text)
            chunks[key] = chunk
            scores[key] = scores.get(key, 0.0) + kw_weight / (k + rank)
        for rank, (chunk, _) in enumerate(vec_hits, start=1):
            key = (chunk.namespace, chunk.source, chunk.text)
            chunks.setdefault(key, chunk)
            scores[key] = scores.get(key, 0.0) + vec_weight / (k + rank)

        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit]
        return [(chunks[key], score) for key, score in ranked]

    async def search_with_scores_async(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[tuple[KnowledgeChunk, float]]:
        limit = max(1, top_k or self._top_k)
        candidate_k = max(limit * 3, 15)
        results = await asyncio.gather(
            run_cpu(
                self._keyword.search_with_scores,
                query,
                candidate_k,
                namespace=namespace,
                include_global=include_global,
            ),
            self._vector._search_with_scores_async(
                query,
                candidate_k,
                namespace=namespace,
                include_global=include_global,
            ),
            return_exceptions=True,
        )
        kw_res: Any = results[0]
        vec_res: Any = results[1]
        kw_hits: list[tuple[KnowledgeChunk, float]] = []
        if isinstance(kw_res, BaseException):
            logger.warning(f"混合检索 BM25 分支失败: {kw_res}")
        else:
            kw_hits = cast(list[tuple[KnowledgeChunk, float]], kw_res)
        vec_hits: list[tuple[KnowledgeChunk, float]] = []
        if isinstance(vec_res, BaseException):
            logger.warning(f"混合检索向量分支失败，自动降级为 BM25: {vec_res}")
        else:
            vec_hits = cast(list[tuple[KnowledgeChunk, float]], vec_res)
        return self._fuse_rrf(kw_hits, vec_hits, limit)

    def search(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[KnowledgeChunk]:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return [
                chunk
                for chunk, _ in asyncio.run(
                    self.search_with_scores_async(
                        query, top_k, namespace=namespace, include_global=include_global
                    )
                )
            ]
        import concurrent.futures

        future = asyncio.run_coroutine_threadsafe(
            self.search_with_scores_async(
                query, top_k, namespace=namespace, include_global=include_global
            ),
            loop,
        )
        try:
            return [chunk for chunk, _ in future.result(timeout=30)]
        except concurrent.futures.TimeoutError:
            logger.warning("混合检索超时（30s），降级使用 BM25 同步检索")
            return self._keyword.search(
                query, top_k, namespace=namespace, include_global=include_global
            )

    def build_reference(
        self,
        query: str,
        max_chars: int,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> str:
        hits = self.search(query, namespace=namespace, include_global=include_global)
        return _format_reference(hits, max_chars)

    def add_document(
        self,
        name: str,
        content: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> Path:
        path = self._keyword.add_document(name, content, namespace=namespace, suffix=suffix)
        try:
            self._vector.reload_sync()
        except Exception as exc:
            logger.warning(f"混合知识库向量同步失败（文件已入 BM25）: {exc}")
        return path

    async def add_document_async(
        self,
        name: str,
        content: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> Path:
        ns = normalize_namespace(namespace)
        path = self._keyword.add_document(name, content, namespace=ns, suffix=suffix)
        try:
            await self._vector.reindex_document_async(path, namespace=ns)
        except Exception as exc:
            logger.warning(f"混合知识库向量同步失败（文件已入 BM25）: {exc}")
        return path

    def remove_document(self, name: str, *, namespace: str = DEFAULT_NAMESPACE) -> bool:
        ns = normalize_namespace(namespace)
        path = self._keyword.resolve_document_path(name, namespace=ns)
        if path is None:
            return False
        ok = self._keyword.remove_document(name, namespace=ns)
        if ok:
            try:
                self._vector.reload_sync()
            except Exception as exc:
                logger.warning(f"混合知识库向量删除同步失败: {exc}")
        return ok

    async def remove_document_async(self, name: str, *, namespace: str = DEFAULT_NAMESPACE) -> bool:
        ns = normalize_namespace(namespace)
        path = self._keyword.resolve_document_path(name, namespace=ns)
        if path is None:
            return False
        ok = self._keyword.remove_document(name, namespace=ns)
        if ok:
            try:
                await self._vector.delete_document_vectors_async(path.stem, namespace=ns)
            except Exception as exc:
                logger.warning(f"混合知识库向量删除同步失败: {exc}")
        return ok

    def resolve_document_path(
        self, raw_name: str, *, namespace: str = DEFAULT_NAMESPACE
    ) -> Path | None:
        return self._keyword.resolve_document_path(raw_name, namespace=namespace)

    def list_documents(self, namespace: str | None = None) -> list[dict[str, Any]]:
        return self._keyword.list_documents(namespace=namespace)

    def list_namespaces(self) -> list[dict[str, Any]]:
        return self._keyword.list_namespaces()


class KnowledgeStore:
    """知识库统一门面：根据 mode 选择 keyword / vector / hybrid 后端

    对外 API 与旧版 KnowledgeStore 完全兼容，调用方无需感知后端差异。
    """

    def __init__(
        self,
        root: Path,
        mode: str = "keyword",
        chunk_size: int = 400,
        chunk_overlap: int = 50,
        top_k: int = 3,
        embedding_model: str = "",
        embedding_api_url: str = "",
        embedding_api_key: str = "",
        collection_name: str = "qingci_knowledge",
        hybrid_alpha: float = 0.5,
        rrf_k: int = 60,
    ):
        self._mode = mode
        self._backend: KeywordKnowledgeStore | VectorKnowledgeStore | HybridKnowledgeStore
        if mode in ("vector", "hybrid"):
            try:
                import lancedb  # noqa: F401

                if mode == "hybrid":
                    self._backend = HybridKnowledgeStore(
                        root=root,
                        chunk_size=chunk_size,
                        chunk_overlap=chunk_overlap,
                        top_k=top_k,
                        embedding_model=embedding_model or "text-embedding-3-small",
                        embedding_api_url=embedding_api_url,
                        embedding_api_key=embedding_api_key,
                        collection_name=collection_name,
                        alpha=hybrid_alpha,
                        rrf_k=rrf_k,
                    )
                else:
                    self._backend = VectorKnowledgeStore(
                        root=root,
                        chunk_size=chunk_size,
                        chunk_overlap=chunk_overlap,
                        top_k=top_k,
                        embedding_model=embedding_model or "text-embedding-3-small",
                        embedding_api_url=embedding_api_url,
                        embedding_api_key=embedding_api_key,
                        collection_name=collection_name,
                    )
            except ModuleNotFoundError:
                logger.warning(
                    "lancedb 未安装，%s 模式不可用，已回退到 keyword 模式。"
                    "如需语义/混合检索请安装：uv pip install 'qingci-bot-ce[vector]'",
                    mode,
                )
                self._mode = "keyword"
                self._backend = KeywordKnowledgeStore(
                    root=root,
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                    top_k=top_k,
                )
        else:
            self._backend = KeywordKnowledgeStore(
                root=root,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                top_k=top_k,
            )

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def root(self) -> Path:
        return self._backend.root

    @property
    def chunk_count(self) -> int:
        return self._backend.chunk_count

    def reload(self) -> int:
        backend = self._backend
        if isinstance(backend, VectorKnowledgeStore):
            return backend.reload_sync()
        return backend.reload()

    async def reload_async(self) -> int:
        """异步重建索引（避免阻塞事件循环）"""
        backend = self._backend
        if isinstance(backend, VectorKnowledgeStore | HybridKnowledgeStore):
            return (
                await backend.reload()
                if isinstance(backend, VectorKnowledgeStore)
                else await backend.reload_async()
            )
        return cast(int, await run_cpu(backend.reload))

    def search(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[KnowledgeChunk]:
        return self._backend.search(
            query, top_k, namespace=namespace, include_global=include_global
        )

    async def search_with_scores_async(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[tuple[KnowledgeChunk, float]]:
        backend = self._backend
        if isinstance(backend, HybridKnowledgeStore):
            return await backend.search_with_scores_async(
                query, top_k, namespace=namespace, include_global=include_global
            )
        if isinstance(backend, VectorKnowledgeStore):
            return await backend._search_with_scores_async(
                query, top_k, namespace=namespace, include_global=include_global
            )
        return cast(
            list[tuple[KnowledgeChunk, float]],
            await run_cpu(
                backend.search_with_scores,
                query,
                top_k,
                namespace=namespace,
                include_global=include_global,
            ),
        )

    async def search_async(
        self,
        query: str,
        top_k: int | None = None,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> list[KnowledgeChunk]:
        hits = await self.search_with_scores_async(
            query, top_k, namespace=namespace, include_global=include_global
        )
        return [chunk for chunk, _ in hits]

    def build_reference(
        self,
        query: str,
        max_chars: int,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> str:
        return self._backend.build_reference(
            query, max_chars, namespace=namespace, include_global=include_global
        )

    async def build_reference_async(
        self,
        query: str,
        max_chars: int,
        *,
        namespace: str | None = None,
        include_global: bool = True,
    ) -> str:
        """异步构造参考资料（支持命名空间隔离）"""
        hits = await self.search_async(query, namespace=namespace, include_global=include_global)
        return _format_reference(hits, max_chars)

    def add_document(
        self,
        name: str,
        content: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> Path:
        return self._backend.add_document(name, content, namespace=namespace, suffix=suffix)

    async def add_document_async(
        self,
        name: str,
        content: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        suffix: str = ".txt",
    ) -> Path:
        backend = self._backend
        if isinstance(backend, VectorKnowledgeStore | HybridKnowledgeStore):
            return await backend.add_document_async(
                name, content, namespace=namespace, suffix=suffix
            )
        return backend.add_document(name, content, namespace=namespace, suffix=suffix)

    def remove_document(
        self,
        name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> bool:
        return self._backend.remove_document(name, namespace=namespace)

    async def remove_document_async(
        self,
        name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> bool:
        backend = self._backend
        if isinstance(backend, VectorKnowledgeStore | HybridKnowledgeStore):
            return await backend.remove_document_async(name, namespace=namespace)
        return backend.remove_document(name, namespace=namespace)

    def resolve_document_path(
        self,
        raw_name: str,
        *,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> Path | None:
        return self._backend.resolve_document_path(raw_name, namespace=namespace)

    def list_documents(self, namespace: str | None = None) -> list[dict[str, Any]]:
        return self._backend.list_documents(namespace=namespace)

    def list_namespaces(self) -> list[dict[str, Any]]:
        return self._backend.list_namespaces()
