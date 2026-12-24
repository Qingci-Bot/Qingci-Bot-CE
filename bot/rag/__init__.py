# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""轻量知识库（RAG）模块 - 支持 BM25 关键词、向量与混合检索及命名空间隔离"""

from .knowledge import (
    ALL_NAMESPACES,
    DEFAULT_NAMESPACE,
    HybridKnowledgeStore,
    KeywordKnowledgeStore,
    KnowledgeChunk,
    KnowledgeStore,
    VectorKnowledgeStore,
    group_namespace,
    normalize_namespace,
)

__all__ = [
    "ALL_NAMESPACES",
    "DEFAULT_NAMESPACE",
    "HybridKnowledgeStore",
    "KeywordKnowledgeStore",
    "KnowledgeChunk",
    "KnowledgeStore",
    "VectorKnowledgeStore",
    "group_namespace",
    "normalize_namespace",
]
