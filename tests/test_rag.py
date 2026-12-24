# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""知识库（RAG）测试：BM25 关键词、命名空间隔离、向量与 RRF 混合检索"""

import builtins
from pathlib import Path

import pytest

from bot.rag import (
    ALL_NAMESPACES,
    HybridKnowledgeStore,
    KeywordKnowledgeStore,
    KnowledgeStore,
    VectorKnowledgeStore,
    group_namespace,
    normalize_namespace,
)


def _store(tmp_path: Path) -> KeywordKnowledgeStore:
    return KeywordKnowledgeStore(root=tmp_path / "knowledge", chunk_size=10, chunk_overlap=2)


def test_add_document_incremental(tmp_path, monkeypatch):
    """add_document 增量索引：不触发全量 reload"""
    store = _store(tmp_path)

    def _boom():
        raise AssertionError("增量 add 不应触发全量 reload")

    monkeypatch.setattr(store, "reload", _boom)

    p1 = store.add_document("doc_a", "北京 上海 广州")
    assert p1.exists()
    assert store.chunk_count > 0

    before = store.chunk_count
    store.add_document("doc_b", "深圳 杭州 成都")
    assert store.chunk_count > before
    assert store.search("北京")


def test_remove_document_incremental(tmp_path, monkeypatch):
    """remove_document 增量索引：仅剔除被删分块，不触发全量 reload"""
    store = _store(tmp_path)
    store.add_document("doc_a", "北京 上海")
    store.add_document("doc_b", "深圳 杭州")

    def _boom():
        raise AssertionError("增量 remove 不应触发全量 reload")

    monkeypatch.setattr(store, "reload", _boom)

    total_before = store.chunk_count
    assert store.remove_document("doc_a") is True
    assert store.chunk_count < total_before
    assert not store.search("北京")
    assert store.search("深圳")
    assert store.remove_document("doc_a") is False


def test_remove_document_preserves_other_chunks(tmp_path):
    """删除某文档后，其他文档的分块对象保持不变（增量而非重建）"""
    store = _store(tmp_path)
    store.add_document("doc_a", "alpha beta")
    store.add_document("doc_b", "gamma delta")

    doc_b_chunks = [c for c in store._chunks if c.source == "doc_b"]
    assert doc_b_chunks

    store.remove_document("doc_a")
    remaining = [c for c in store._chunks if c.source == "doc_b"]
    assert remaining == doc_b_chunks


def test_reload_full_reindex(tmp_path):
    """reload 全量重建索引，与增量结果一致"""
    store = _store(tmp_path)
    store.add_document("doc_a", "北京 上海")
    store.add_document("doc_b", "深圳 杭州")

    text_chunks_a = sorted(c.text for c in store._chunks if c.source == "doc_a")
    count_before = store.chunk_count

    store.reload()
    assert store.chunk_count == count_before
    assert sorted(c.text for c in store._chunks if c.source == "doc_a") == text_chunks_a


def test_vector_and_hybrid_fall_back_to_keyword_when_lancedb_missing(tmp_path, monkeypatch):
    """lancedb 未安装时，vector / hybrid 模式均回退到 keyword 后端"""
    real_import = builtins.__import__

    def _block_lancedb(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "lancedb":
            raise ModuleNotFoundError("No module named 'lancedb'", name="lancedb")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _block_lancedb)

    for mode in ("vector", "hybrid"):
        store = KnowledgeStore(root=tmp_path / f"kb_{mode}", mode=mode)
        assert store.mode == "keyword", f"lancedb 缺失时 {mode} 应回退到 keyword 模式"
        assert isinstance(store._backend, KeywordKnowledgeStore)
        store.add_document("doc_a", "北京 上海 广州")
        assert store.search("北京")


def test_bm25_idf_and_top_k_ranking(tmp_path):
    """BM25 应同时兼顾词频与稀缺词（IDF）权重"""
    store = KeywordKnowledgeStore(root=tmp_path / "kb", chunk_size=200, chunk_overlap=20)
    store.add_document("common_only", "项目 项目 项目 文档 文档 说明")
    store.add_document("rare_match", "项目 量子密钥 说明")
    store.add_document("other1", "项目 常规流程")
    store.add_document("other2", "项目 常规维护")

    hits = store.search_with_scores("项目 量子密钥", top_k=2)
    assert len(hits) == 2
    assert hits[0][0].source == "rare_match"
    assert hits[0][1] > hits[1][1]


def test_search_returns_top_k_by_score(tmp_path):
    """检索按得分取 top-k：高分分块优先，且数量不超过 top_k"""
    store = _store(tmp_path)
    store.add_document("weak", "北京")
    store.add_document("strong", "北京 北京 北京")

    hits = store.search("北京", top_k=1)
    assert len(hits) == 1
    assert hits[0].source == "strong"
    assert len(store.search("北京", top_k=2)) == 2


def test_search_no_hit_returns_empty(tmp_path):
    store = _store(tmp_path)
    store.add_document("doc_a", "北京 上海")
    assert store.search("不存在的词") == []


def test_namespace_helpers_and_isolation(tmp_path):
    """命名空间校验、群号映射、检索隔离与 include_global 语义"""
    assert normalize_namespace(None) == "global"
    assert normalize_namespace("default") == "global"
    assert group_namespace(0) == "global"
    assert group_namespace(123456) == "group_123456"
    with pytest.raises(ValueError):
        normalize_namespace("../escape")

    store = KeywordKnowledgeStore(root=tmp_path / "kb", chunk_size=200, chunk_overlap=20)
    store.add_document("pub", "公共知识 报销流程", namespace="global")
    store.add_document("g100", "专属秘密 群一百代号", namespace="group_100")
    store.add_document("g200", "专属秘密 群二百代号", namespace="group_200")

    # 群 100 默认含 global，绝不泄露群 200
    hits_g100 = store.search(
        "专属秘密 公共知识", top_k=10, namespace="group_100", include_global=True
    )
    sources_g100 = {c.source for c in hits_g100}
    assert "g100" in sources_g100
    assert "pub" in sources_g100
    assert "g200" not in sources_g100

    # 关闭 include_global 时仅命中本群
    hits_only = store.search(
        "专属秘密 公共知识", top_k=10, namespace="group_100", include_global=False
    )
    assert {c.source for c in hits_only} == {"g100"}

    # 通配符列出全部命名空间文档
    all_docs = store.list_documents(namespace=ALL_NAMESPACES)
    assert {(d["namespace"], d["name"]) for d in all_docs} == {
        ("global", "pub"),
        ("group_100", "g100"),
        ("group_200", "g200"),
    }
    ns_names = [item["name"] for item in store.list_namespaces()]
    assert ns_names[0] == "global"
    assert {"group_100", "group_200"}.issubset(ns_names)

    # reload 后命名空间完整保持
    store.reload()
    assert len(store.list_documents(namespace="group_100")) == 1
    assert store.remove_document("g100", namespace="group_200") is False
    assert store.remove_document("g100", namespace="group_100") is True
    assert store.list_documents(namespace="group_100") == []


async def test_keyword_search_async_matches_sync_result(tmp_path):
    """异步检索（线程池卸载）结果与同步检索一致，不改变语义"""
    store = KnowledgeStore(root=tmp_path / "knowledge")
    store.add_document("doc_a", "北京 上海 广州")

    sync_hits = store.search("上海")
    async_hits = await store.search_async("上海")
    assert [c.text for c in async_hits] == [c.text for c in sync_hits]


async def test_keyword_reload_async_keeps_index(tmp_path):
    """异步重建索引（线程池卸载）后索引仍可用"""
    store = KnowledgeStore(root=tmp_path / "knowledge")
    store.add_document("doc_a", "北京 上海")
    count_before = store.chunk_count

    assert await store.reload_async() == count_before
    assert store.search("北京")


async def test_vector_store_namespace_isolation_and_legacy_table(tmp_path, monkeypatch):
    """VectorKnowledgeStore 支持命名空间隔离并兼容旧版无 namespace 列 LanceDB 表"""
    pytest.importorskip("lancedb")
    pa = pytest.importorskip("pyarrow")
    store = VectorKnowledgeStore(root=tmp_path / "vkb", chunk_size=200, chunk_overlap=20)

    def _fake_vec(text: str) -> list[float]:
        if "群一百" in text or "alpha" in text:
            return [1.0, 0.0, 0.0]
        if "群二百" in text or "beta" in text:
            return [0.95, 0.05, 0.0]
        return [0.0, 1.0, 0.0]

    async def _fake_embed(texts: list[str]) -> list[list[float]]:
        return [_fake_vec(t) for t in texts]

    monkeypatch.setattr(store, "_embed", _fake_embed)

    await store.add_document_async("pub", "公共说明", namespace="global")
    await store.add_document_async("g100", "群一百 alpha 资料", namespace="group_100")
    await store.add_document_async("g200", "群二百 beta 资料", namespace="group_200")

    hits = await store._search_with_scores_async(
        "alpha", top_k=5, namespace="group_100", include_global=False
    )
    assert {c.source for c, _ in hits} == {"g100"}
    assert all(c.namespace == "group_100" for c, _ in hits)

    # 验证旧表（无 namespace 列）在非 global 仅查时返回空、global 查询正常
    legacy_store = VectorKnowledgeStore(root=tmp_path / "legacy", chunk_size=200, chunk_overlap=20)
    monkeypatch.setattr(legacy_store, "_embed", _fake_embed)
    db = legacy_store._get_db()
    tbl = pa.table(
        {
            "id": pa.array(["1"], type=pa.string()),
            "vector": pa.array([[1.0, 0.0, 0.0]], type=pa.list_(pa.float32())),
            "text": pa.array(["旧版全局 alpha"], type=pa.string()),
            "source": pa.array(["old"], type=pa.string()),
        }
    )
    legacy_store._table = db.create_table(legacy_store._collection_name, tbl)
    assert (
        await legacy_store._search_with_scores_async(
            "alpha", namespace="group_999", include_global=False
        )
        == []
    )
    global_hits = await legacy_store._search_with_scores_async("alpha", namespace="global")
    assert len(global_hits) == 1 and global_hits[0][0].namespace == "global"


async def test_hybrid_store_rrf_alpha_and_fallback(tmp_path, monkeypatch):
    """HybridKnowledgeStore 支持 RRF 融合、alpha 权重与向量故障自动降级 BM25"""
    pytest.importorskip("lancedb")
    pytest.importorskip("pyarrow")
    store = HybridKnowledgeStore(
        root=tmp_path / "hkb",
        chunk_size=200,
        chunk_overlap=20,
        alpha=0.9,
        rrf_k=2,
    )

    async def _embed(texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for t in texts:
            if "semantic_doc" in t or "问题" in t:
                out.append([1.0, 0.0, 0.0])
            elif "mid_doc" in t:
                out.append([0.6, 0.4, 0.0])
            else:
                out.append([0.0, 1.0, 0.0])
        return out

    monkeypatch.setattr(store._vector, "_embed", _embed)

    await store.add_document_async("kw_doc", "精确口令 精确口令 测试", namespace="group_10")
    await store.add_document_async("vec_doc", "semantic_doc 语义背景", namespace="group_10")
    await store.add_document_async("mid_doc", "mid_doc 中间文档", namespace="group_10")
    await store.add_document_async("other_ns", "semantic_doc 跨群资料", namespace="group_20")

    # alpha=0.9 偏向向量结果：vec_doc (rank1 向量) 排第一，且绝不泄露 group_20
    hits = await store.search_with_scores_async(
        "问题 精确口令", top_k=5, namespace="group_10", include_global=False
    )
    assert hits
    assert {c.namespace for c, _ in hits} == {"group_10"}
    assert hits[0][0].source == "vec_doc"
    assert any(c.source == "kw_doc" for c, _ in hits)

    # alpha=0.1 偏向 BM25：精确匹配的 kw_doc 跃居第一
    store._alpha = 0.1
    kw_first = await store.search_with_scores_async(
        "问题 精确口令", top_k=5, namespace="group_10", include_global=False
    )
    assert kw_first[0][0].source == "kw_doc"

    # 向量异常时自动降级 BM25，不抛异常
    async def _boom(_texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding 服务不可用")

    monkeypatch.setattr(store._vector, "_embed", _boom)
    fallback_hits = await store.search_with_scores_async(
        "精确口令", top_k=3, namespace="group_10", include_global=False
    )
    assert fallback_hits and fallback_hits[0][0].source == "kw_doc"
