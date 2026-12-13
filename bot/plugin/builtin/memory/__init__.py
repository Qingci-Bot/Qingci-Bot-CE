# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置记忆插件「大肥鱼记得你」- 上下文与记忆的唯一负责人

## 它接管了什么

1.23 之前，「上下文管理」（按条数裁剪、超 token 就让模型摘要压缩）写死在
``LLMManager`` 里。本插件把这份能力接过来：框架只保留一个注入点
（``LLMManager.set_memory_provider``），裁剪与压缩策略、记忆分层、演化规则
全部在插件侧。框架剩下的只是「按插件的决定把会话表写一致」——那是存储
一致性问题，不是记忆策略问题。

内置插件不可移除（见 ``bot/plugin/_loading._BUILTIN_PLUGINS``），所以不必担心
「插件不在时记忆能力凭空消失」；即使加载异常，框架也会退回只做硬裁剪的
``FallbackMemoryProvider`` 兜底，保证上下文不会无限增长。

## 三层记忆

| 层 | 载体 | 生命周期 |
| --- | --- | --- |
| 短期 | 会话窗口（框架内存 + 会话表），本插件参与裁剪/摘要 | 会话内；``/clear`` 即清 |
| 长期 | ``memory.db`` 的 ``tier='long'`` | 随久未命中指数衰减，低于下限遗忘 |
| 永久 | ``memory.db`` 的 ``tier='permanent'`` | 不衰减不遗忘，只能显式删除 |

## 自主演化（四件事，均在后台进行，不阻塞回复）

1. **强化**：被召回并实际注入提示词 → 命中数 +1、显著性上调
2. **遗忘**：长期记忆按半衰期衰减，低于下限自动删除（永久层豁免）
3. **晋升**：反复命中且足够重要的长期记忆自动升为永久（可关）
4. **归并**：高度相似的记忆合并，保留更重要的一条，命中数累加

## 配置（``plugins.memory``，全部有默认值，可整节省略）

支持通过 WebUI 插件配置抽屉可视化调整并热生效，或写入 ``config.yaml``。
生产误配不会致命：任何一项解析失败都退回默认值并记 WARNING，记忆功能降级而不是把 bot 拖挂。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

from ....llm.memory import HistoryDecision, SummaryPolicy
from ....llm.tools import get_current_chat_context
from ...base import PluginBase
from ...matcher import MatcherContext, on_command
from ...permission import EVERYONE
from ...protocol.base import PluginStatus
from ...subcommands import with_subcommands
from . import emotion
from .extract import Fact, extract_facts
from .graph import MAX_NODES, build_graph
from .store import (
    SCOPE_USER,
    TIER_LONG,
    TIER_PERMANENT,
    Memory,
    MemoryStore,
    ScopeId,
    normalize_scope_id,
    similarity,
)

logger = logging.getLogger("qingci-bot.plugin.memory")

# 注入提示词的记忆块标题：放在系统提示词末尾，尽量贴近模型注意力的末端
_INJECT_HEADER = (
    "\n\n[记忆] 你记得关于对方的这些事（按重要度排序）。"
    "它们来自过去的对话，可能已经过时——与当前消息冲突时，一律以当前消息为准：\n"
)

_MAX_TOOL_CONTENT_LEN = 120


def _memory_to_dict(m: Memory) -> dict[str, Any]:
    """将 Memory 记录序列化为 JSON 友好字典（供 Web API / exports 复用）"""
    return {
        "id": m.id,
        "scope": m.scope,
        "user": str(m.scope_id),
        "tier": m.tier,
        "content": m.content,
        "importance": round(float(m.importance), 3),
        "hits": int(m.hits),
        "created_at": m.created_at,
        "last_hit_at": m.last_hit_at,
        "source": m.source,
    }


def _emotion_payload(state: emotion.EmotionState) -> dict[str, Any]:
    """将情绪状态转为可序列化结构"""
    return {
        "mood": round(state.mood, 3),
        "energy": round(state.energy, 3),
        "affinity": round(state.affinity, 3),
        "patience": round(state.patience, 3),
        "turns": state.turns,
        "description": emotion.describe(state),
        "is_neutral": state.is_neutral,
    }


class _MemoryPluginConfig(BaseModel):
    """WebUI 自动生成插件配置抽屉的 Pydantic Schema

    字段全部采用扁平基元类型，确保 WebUI ``PluginConfigDrawer`` 能直接渲染为开关与数字框；
    同时通过前置校验器兼容旧版 ``emotion: {enabled: ...}`` 嵌套写法。
    """

    model_config = {"extra": "ignore"}

    enabled: bool = Field(
        default=True,
        title="启用记忆插件",
        description="关闭后不再参与对话增强、历史管理与自动提炼（/memory 命令仍可用）",
    )
    emotion_enabled: bool = Field(
        default=True,
        title="启用情绪系统",
        description="根据互动动态调整回复语气（四维状态，按用户隔离并随时间向基线回归）",
    )
    max_inject_chars: int = Field(
        default=600,
        ge=0,
        le=4000,
        title="提示词注入字符上限",
        description="单次对话注入到系统提示词的记忆最大字符数",
    )
    recall_limit: int = Field(
        default=8,
        ge=0,
        le=50,
        title="单次召回条数上限",
        description="每次回复最多召回并参与排序的记忆条数",
    )
    extract: bool = Field(
        default=True,
        title="自动提炼记忆",
        description="从用户消息中按规则自动提炼称呼、偏好、禁忌等长期事实",
    )
    auto_promote: bool = Field(
        default=True,
        title="自动晋升永久记忆",
        description="反复命中且显著度高的长期记忆自动升为永久记忆",
    )
    decay_half_life_days: float = Field(
        default=30.0,
        ge=0.0,
        le=3650.0,
        title="长期记忆半衰期（天）",
        description="长期记忆久未命中时显著度减半的天数，0 表示不衰减",
    )
    decay_floor: float = Field(
        default=0.15,
        ge=0.0,
        le=1.0,
        title="遗忘阈值",
        description="长期记忆显著度低于该值时在演化中自动遗忘",
    )
    evolve_interval_seconds: int = Field(
        default=3600,
        ge=0,
        le=86400,
        title="演化节流间隔（秒）",
        description="后台衰减、晋升与归并的最小间隔，0 表示仅手动或对话结束不节流触发",
    )
    merge_threshold: float = Field(
        default=0.9,
        ge=0.5,
        le=1.0,
        title="重复归并阈值",
        description="两条记忆文本相似度达到该值时自动合并为一条",
    )

    @model_validator(mode="before")
    @classmethod
    def _compat_nested_emotion(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if "emotion_enabled" not in data and "emotion" in data:
            em = data.get("emotion")
            if isinstance(em, dict) and "enabled" in em:
                out = dict(data)
                out["emotion_enabled"] = bool(em["enabled"])
                return out
            if isinstance(em, bool):
                out = dict(data)
                out["emotion_enabled"] = em
                return out
        return data


@dataclass(slots=True)
class MemorySettings:
    """``plugins.memory`` 配置（每项都有安全默认值）"""

    enabled: bool = True
    # 单次注入提示词的最大字符数：记忆是"锦上添花"，不能把对话预算吃光
    max_inject_chars: int = 600
    # 单次召回条数上限
    recall_limit: int = 8
    # 是否从用户消息里提炼长期记忆
    extract: bool = True
    # 反复命中的长期记忆是否自动升为永久
    auto_promote: bool = True
    # 长期记忆半衰期（天）：越小忘得越快
    decay_half_life_days: float = 30.0
    # 显著性低于该值即遗忘
    decay_floor: float = 0.15
    # 演化（衰减/晋升/归并）节流间隔（秒）
    evolve_interval_seconds: int = 3600
    # 相似度达到该值即视为重复并合并
    merge_threshold: float = 0.9
    # 情绪系统（四维状态 + 按用户隔离 + 向基线回归）。关掉后不注入也不更新，
    # 但已有状态保留：重新开启即接着用
    emotion: bool = True

    @classmethod
    def from_config(cls, raw: Any) -> MemorySettings:
        """从 ``plugins.memory`` 字典或 Pydantic Config 解析；类型不对的项退回默认值"""
        if hasattr(raw, "model_dump"):
            raw = raw.model_dump()
        if not isinstance(raw, dict):
            return cls()
        defaults = cls()
        s = cls()
        # 情绪同时兼容扁平 emotion_enabled（WebUI Schema）与旧嵌套 emotion.enabled
        if "emotion_enabled" in raw:
            s.emotion = bool(raw["emotion_enabled"])
        else:
            emotion_cfg = raw.get("emotion")
            if isinstance(emotion_cfg, dict) and "enabled" in emotion_cfg:
                s.emotion = bool(emotion_cfg["enabled"])
            elif isinstance(emotion_cfg, bool):
                s.emotion = emotion_cfg

        for field_name in (
            "enabled",
            "extract",
            "auto_promote",
        ):
            if field_name in raw:
                setattr(s, field_name, bool(raw[field_name]))
        for field_name, caster in (
            ("max_inject_chars", int),
            ("recall_limit", int),
            ("evolve_interval_seconds", int),
            ("decay_half_life_days", float),
            ("decay_floor", float),
            ("merge_threshold", float),
        ):
            if field_name in raw:
                try:
                    setattr(s, field_name, caster(raw[field_name]))
                except (TypeError, ValueError):
                    logger.warning(
                        f"plugins.memory.{field_name} 解析失败，使用默认值 "
                        f"{getattr(defaults, field_name)!r}: {raw[field_name]!r}"
                    )
        # 明显不合理的值夹到可用区间，避免配置笔误把记忆彻底关掉
        s.max_inject_chars = max(0, s.max_inject_chars)
        s.recall_limit = max(0, s.recall_limit)
        s.decay_half_life_days = max(0.0, s.decay_half_life_days)
        s.decay_floor = min(max(s.decay_floor, 0.0), 1.0)
        s.merge_threshold = min(max(s.merge_threshold, 0.5), 1.0)
        s.evolve_interval_seconds = max(0, s.evolve_interval_seconds)
        return s


class MemoryPlugin(PluginBase):
    """记忆插件：短期/长期/永久三层 + 自主演化"""

    Config = _MemoryPluginConfig

    name = "memory"
    category = "记忆"
    version = "1.0.0"
    author = "Qingci-Bot CE"
    description = "记忆管理：短期/长期/永久三层记忆，支持自主演化（强化·遗忘·晋升·归并）"

    def __init__(self) -> None:
        super().__init__()
        self._store: MemoryStore | None = None
        self._settings = MemorySettings()
        self._runtime_disabled = False
        # 实例级 scheduler owner：防止热重载时旧实例卸载清掉新实例刚刚注册的任务
        self._scheduler_owner = f"{self.name}@{id(self)}"
        # 实例级注册的工具句柄：用于安全注销，避免误删新实例注册的同名工具
        self._registered_tools: dict[str, Callable[..., Any]] = {}
        # 进程内零 DB 计数器（供 Prometheus /api/metrics 采集）
        self._metrics_counts: dict[str, int] = {
            "recalls": 0,
            "injections": 0,
            "emotion_injections": 0,
            "extractions": 0,
            "summaries": 0,
            "tool_calls": 0,
            "evolutions": 0,
        }

    # ============ 生命周期与运行态联动 ============

    def _resolve_raw_config(self) -> Any:
        if self.plugin_config is not None:
            return self.plugin_config
        if self.config is not None:
            plugins_cfg = getattr(self.config, "plugins", None) or {}
            if isinstance(plugins_cfg, dict):
                return plugins_cfg.get("memory")
        return {}

    def _is_runtime_active(self) -> bool:
        return (
            self._store is not None
            and self._settings.enabled
            and not self._runtime_disabled
            and self._status != PluginStatus.DISABLED
        )

    def _sync_runtime_bindings(self) -> None:
        """按当前开关与插件状态同步 LLM 提供方、Function Calling 工具与定时演化任务"""
        if self._is_runtime_active():
            if self.llm is not None:
                setter = getattr(self.llm, "set_memory_provider", None)
                if callable(setter):
                    setter(self)
                else:
                    logger.warning("LLM 管理器缺少 set_memory_provider，记忆插件仅提供命令")
            self._register_llm_tools()
            self._schedule_evolve()
        else:
            self._unbind_runtime(reset_provider=True)

    def _unbind_runtime(self, *, reset_provider: bool = True) -> None:
        if reset_provider and self.llm is not None:
            current_mem = getattr(self.llm, "memory", None)
            if current_mem is self:
                setter = getattr(self.llm, "set_memory_provider", None)
                if callable(setter):
                    setter(None)
        self._unregister_llm_tools()
        self._unschedule_evolve()

    def _register_llm_tools(self) -> None:
        """注册用户隔离的记忆 Function Calling 工具（仅当 tool_registry 就绪时）"""
        registry = self.tool_registry
        if registry is None and self.llm is not None:
            registry = getattr(self.llm, "tool_registry", None)
        if registry is None:
            return

        specs: list[tuple[str, str, dict[str, Any], Callable[..., Any]]] = [
            (
                "memory_search",
                "按关键词检索当前用户的长期与永久记忆。当对话中需要回忆对方过去提过的事实、偏好或约定，而当前提示词未包含时使用。",
                {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "要检索的关键词或问题",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "最多返回条数，默认 5，范围 1..20",
                        },
                    },
                    "required": ["query"],
                },
                self._tool_search,
            ),
            (
                "memory_save",
                "为当前用户保存或强化一条记忆事实（禁止保存敏感凭据或长篇大论，单条不超过 120 字）。",
                {
                    "type": "object",
                    "properties": {
                        "content": {
                            "type": "string",
                            "description": "简洁客观的事实陈述，例如「对方喜欢喝拿铁」",
                        },
                        "permanent": {
                            "type": "boolean",
                            "description": "是否设为永久记忆（仅当对方明确要求永远记住时为 true）",
                        },
                    },
                    "required": ["content"],
                },
                self._tool_save,
            ),
            (
                "memory_forget",
                "删除当前用户名下指定编号的记忆（当用户明确要求忘掉某事或旧事实已完全作废时使用，编号可通过 memory_search 获取）。",
                {
                    "type": "object",
                    "properties": {
                        "memory_id": {
                            "type": "integer",
                            "description": "要删除的记忆编号",
                        },
                    },
                    "required": ["memory_id"],
                },
                self._tool_forget,
            ),
        ]
        for tool_name, desc, params, handler in specs:
            try:
                registry.register(tool_name, desc, params, handler, replace=True)
                self._registered_tools[tool_name] = handler
            except Exception:
                logger.exception(f"注册记忆工具 {tool_name} 失败")

    def _unregister_llm_tools(self) -> None:
        if not self._registered_tools:
            return
        registry = self.tool_registry
        if registry is None and self.llm is not None:
            registry = getattr(self.llm, "tool_registry", None)
        if registry is not None:
            for tool_name, handler in list(self._registered_tools.items()):
                try:
                    registry.unregister(tool_name, handler=handler)
                except TypeError:
                    # 兼容未扩展 handler 参数的自定义 registry 替身
                    registry.unregister(tool_name)
                except Exception:
                    logger.debug(f"注销记忆工具 {tool_name} 失败", exc_info=True)
        self._registered_tools.clear()

    def _schedule_evolve(self) -> None:
        scheduler = self.scheduler
        interval = self._settings.evolve_interval_seconds
        if scheduler is None or interval <= 0:
            self._unschedule_evolve()
            return
        try:
            scheduler.add_job(
                self._scheduled_evolve,
                "interval",
                job_id="evolve",
                owner=self._scheduler_owner,
                seconds=max(60, interval),
            )
        except Exception:
            logger.exception("注册记忆定时演化任务失败")

    def _unschedule_evolve(self) -> None:
        scheduler = self.scheduler
        if scheduler is None:
            return
        try:
            scheduler.remove_jobs_by_owner(self._scheduler_owner)
        except Exception:
            logger.debug("清理记忆定时演化任务失败", exc_info=True)

    async def on_load(self) -> None:
        self._settings = MemorySettings.from_config(self._resolve_raw_config())
        self._runtime_disabled = False

        self._store = MemoryStore(self.data_dir / "memory.db")
        # 触发一次建表，让配置/路径问题在加载期暴露，而不是等第一条消息
        await asyncio.to_thread(self._store.get_meta, "schema", "")

        # 导出跨插件服务接口（供其他插件通过 self.get_exports("memory") 调用）
        self.export("recall", self.service_recall)
        self.export("remember", self.service_remember)
        self.export("forget", self.service_forget)
        self.export("list_memories", self.service_list)
        self.export("get_emotion", self.service_get_emotion)
        self.export("stats", self.service_stats)

        self._sync_runtime_bindings()
        if not self._settings.enabled:
            logger.info("plugins.memory.enabled=false，记忆插件不参与对话（命令仍可用）")

        # matchers 正常由框架在 on_load 前初始化（PluginManager._init_plugin）。
        # 这里防御式兜底而不是断言：若框架漏了这一步，断言会让整个插件加载
        # 失败，而 PluginManager 只记一条日志——表现为「记忆悄悄没了」，
        # 比少一条命令难查得多。宁可自己建一个列表。
        if self.matchers is None:
            logger.warning("插件 matchers 未被框架初始化，已自行创建")
            self.matchers = []
        self.matchers.append(
            with_subcommands(
                on_command(
                    "memory",
                    permission=EVERYONE,
                    priority=1,
                    block=True,
                    description="记忆与情绪管理",
                )(self._cmd_memory),
                {
                    "（无参数）": "概览：记忆条数与当前情绪",
                    "list [永久]": "列出记忆",
                    "add <内容>": "手动记一条长期记忆",
                    "pin <#编号>": "升为永久记忆",
                    "unpin <#编号>": "取消永久",
                    "forget <#编号>": "删除一条",
                    "search <关键词>": "按相关性搜索",
                    "mood": "查看当前情绪",
                    "stats": "统计信息",
                    "clear": "清空自己的记忆与情绪",
                },
            )
        )
        logger.info(
            f"记忆插件已加载（注入上限 {self._settings.max_inject_chars} 字、"
            f"召回 {self._settings.recall_limit} 条、提炼={'开' if self._settings.extract else '关'}）"
        )

        # Web 管理页面「记忆星图」：静态页（同目录 web/）+ 管理接口。
        # 页面挂在插件卡片上，iframe 打开，鉴权沿用 X-API-Key。
        self.register_page(
            "记忆星图",
            icon="✦",
            static_dir=str(Path(__file__).parent / "web"),
        )
        self.register_api(
            "graph",
            self._api_graph,
            description="记忆星图数据（节点 / 连线 / 统计，只读）",
        )
        self.register_api(
            "list",
            self._api_list,
            description="列出记忆条目（支持按 user_id / tier / 关键词过滤）",
        )
        self.register_api(
            "emotion",
            self._api_emotion,
            description="查询指定用户的当前情绪状态",
        )
        self.register_api(
            "add",
            self._api_add,
            methods=["POST"],
            description="新增一条记忆",
        )
        self.register_api(
            "tier",
            self._api_tier,
            methods=["POST"],
            description="调整记忆层级（长期 / 永久）",
        )
        self.register_api(
            "delete",
            self._api_delete,
            methods=["POST"],
            description="删除指定记忆",
        )
        self.register_api(
            "clear",
            self._api_clear,
            methods=["POST"],
            description="清空指定用户的记忆与情绪",
        )
        self.register_api(
            "evolve",
            self._api_evolve,
            methods=["POST"],
            description="立即触发一次全员记忆演化（衰减 / 晋升 / 归并）",
        )

    async def on_disable(self) -> None:
        """插件被禁用时：交还 LLMManager 记忆接缝、注销工具并停止演化任务"""
        self._runtime_disabled = True
        self._unbind_runtime(reset_provider=True)
        logger.info("记忆插件已禁用（已退回框架兜底上下文管理）")

    async def on_enable(self) -> None:
        """插件恢复启用时：重新接管 LLMManager、恢复工具与定时演化"""
        self._runtime_disabled = False
        self._sync_runtime_bindings()
        logger.info("记忆插件已重新启用")

    async def on_config_update(self) -> None:
        """配置热更新：刷新 MemorySettings 并同步运行期绑定"""
        self._settings = MemorySettings.from_config(self._resolve_raw_config())
        self._sync_runtime_bindings()
        logger.info(
            f"记忆插件配置已热更新（enabled={self._settings.enabled}, "
            f"emotion={self._settings.emotion}, extract={self._settings.extract}）"
        )

    async def on_unload(self) -> None:
        self._unbind_runtime(reset_provider=True)
        if self._store is not None:
            await asyncio.to_thread(self._store.close)
            self._store = None
        logger.info("记忆插件已卸载")

    # ============ 跨插件服务导出（exports） ============

    async def service_recall(
        self, user_id: ScopeId, query: str = "", limit: int = 8
    ) -> list[dict[str, Any]]:
        """供其他插件按用户召回记忆"""
        store = self._store
        uid = self._valid_user_id(user_id)
        if store is None or uid is None:
            return []
        items = await asyncio.to_thread(
            store.recall,
            scope=SCOPE_USER,
            scope_id=uid,
            query=str(query or ""),
            limit=max(1, min(int(limit), 50)),
        )
        return [_memory_to_dict(m) for m in items]

    async def service_remember(
        self,
        user_id: ScopeId,
        content: str,
        *,
        tier: str = TIER_LONG,
        importance: float = 0.7,
        source: str = "plugin",
    ) -> tuple[int, bool]:
        """供其他插件写入一条用户记忆"""
        store = self._store
        uid = self._valid_user_id(user_id)
        if store is None or uid is None:
            raise RuntimeError("记忆存储未就绪或用户 ID 无效")
        target_tier = TIER_PERMANENT if tier == TIER_PERMANENT else TIER_LONG
        mem_id, created = await asyncio.to_thread(
            store.upsert,
            scope=SCOPE_USER,
            scope_id=uid,
            content=content,
            tier=target_tier,
            importance=float(importance),
            source=source,
        )
        await self._emit(
            "memory.saved",
            user_id=uid,
            memory_id=mem_id,
            tier=target_tier,
            source=source,
            created=created,
        )
        return mem_id, created

    async def service_forget(self, user_id: ScopeId, mem_id: int) -> int:
        """供其他插件删除指定用户的一条记忆"""
        store = self._store
        uid = self._valid_user_id(user_id)
        if store is None or uid is None:
            return 0
        deleted = await asyncio.to_thread(
            store.delete, [int(mem_id)], scope=SCOPE_USER, scope_id=uid
        )
        if deleted:
            await self._emit(
                "memory.deleted",
                user_id=uid,
                memory_ids=[int(mem_id)],
                source="plugin",
            )
        return deleted

    async def service_list(
        self, user_id: ScopeId, *, tier: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """供其他插件列出指定用户的记忆"""
        store = self._store
        uid = self._valid_user_id(user_id)
        if store is None or uid is None:
            return []
        tier_val = tier if tier in (TIER_LONG, TIER_PERMANENT) else None
        items = await asyncio.to_thread(
            store.list_memories,
            scope=SCOPE_USER,
            scope_id=uid,
            tier=tier_val,
            limit=max(1, min(int(limit), 500)),
        )
        return [_memory_to_dict(m) for m in items]

    async def service_get_emotion(self, user_id: ScopeId) -> dict[str, Any]:
        """供其他插件读取指定用户当前情绪状态（已做惰性衰减）"""
        store = self._store
        uid = self._valid_user_id(user_id)
        if store is None or uid is None:
            return _emotion_payload(emotion.EmotionState())
        state = await self._current_emotion(store, uid)
        return _emotion_payload(state)

    async def service_stats(self, user_id: ScopeId | None = None) -> dict[str, int | float]:
        """供其他插件或 /status 读取记忆统计（不传 user_id 返回全局统计）"""
        store = self._store
        if store is None:
            return {"long": 0, "permanent": 0, "total": 0, "users": 0, "avg_importance": 0.0}
        if user_id is None:
            return await asyncio.to_thread(store.stats_all)
        uid = self._valid_user_id(user_id)
        if uid is None:
            return {"long": 0, "permanent": 0, "total": 0, "avg_importance": 0.0}
        return await asyncio.to_thread(store.stats, scope=SCOPE_USER, scope_id=uid)

    def runtime_metrics(self) -> dict[str, Any]:
        """返回纯内存运行指标（零 DB 查询，供 /api/metrics 高频采集）"""
        return {
            "active": self._is_runtime_active(),
            "emotion_enabled": self._settings.emotion,
            **self._metrics_counts,
        }

    # ============ EventBus 广播 ============

    async def _emit(self, event_type: str, **data: Any) -> None:
        bus = self.event_bus
        if bus is None:
            return
        try:
            await bus.publish(event_type, **data)
        except Exception:
            logger.debug(f"发布记忆事件 {event_type} 失败", exc_info=True)

    # ============ Function Calling 工具 ============

    async def _tool_search(self, query: str = "", limit: int = 5) -> str:
        self._metrics_counts["tool_calls"] += 1
        ctx = get_current_chat_context()
        uid = self._valid_user_id(ctx.user_id) if ctx is not None else None
        if uid is None:
            return "当前不在对话上下文中，无法检索用户记忆。"
        store = self._store
        if store is None or not self._is_runtime_active():
            return "记忆功能当前未启用。"
        try:
            n = min(max(int(limit), 1), 20)
        except (TypeError, ValueError):
            n = 5
        q = str(query or "").strip()
        items = await asyncio.to_thread(
            store.recall,
            scope=SCOPE_USER,
            scope_id=uid,
            query=q,
            limit=n,
        )
        if q:
            matched = [m for m in items if similarity(q, m.content) > 0 or m.is_permanent]
            items = matched
        if not items:
            return "未找到相关记忆。"
        return "\n".join(self._fmt(m) for m in items)

    async def _tool_save(self, content: str, permanent: bool = False) -> str:
        self._metrics_counts["tool_calls"] += 1
        ctx = get_current_chat_context()
        uid = self._valid_user_id(ctx.user_id) if ctx is not None else None
        if uid is None:
            return "当前不在对话上下文中，无法写入记忆。"
        store = self._store
        if store is None or not self._is_runtime_active():
            return "记忆功能当前未启用。"
        text = str(content or "").strip()
        if not text:
            return "参数错误：记忆内容不能为空。"
        if len(text) > _MAX_TOOL_CONTENT_LEN:
            text = text[:_MAX_TOOL_CONTENT_LEN]
        is_perm = bool(permanent)
        tier = TIER_PERMANENT if is_perm else TIER_LONG
        importance = 0.9 if is_perm else 0.75
        mem_id, created = await asyncio.to_thread(
            store.upsert,
            scope=SCOPE_USER,
            scope_id=uid,
            content=text,
            tier=tier,
            importance=importance,
            source="tool",
        )
        await self._emit(
            "memory.saved",
            user_id=uid,
            memory_id=mem_id,
            tier=tier,
            source="tool",
            created=created,
        )
        if created:
            return f"已记住 #{mem_id}（{'永久' if is_perm else '长期'}）：{text}"
        return f"该记忆已存在（#{mem_id}），已强化其重要度。"

    async def _tool_forget(self, memory_id: int) -> str:
        self._metrics_counts["tool_calls"] += 1
        ctx = get_current_chat_context()
        uid = self._valid_user_id(ctx.user_id) if ctx is not None else None
        if uid is None:
            return "当前不在对话上下文中，无法删除记忆。"
        store = self._store
        if store is None or not self._is_runtime_active():
            return "记忆功能当前未启用。"
        try:
            mid = int(memory_id)
        except (TypeError, ValueError):
            return "参数错误：memory_id 必须是整数。"
        deleted = await asyncio.to_thread(store.delete, [mid], scope=SCOPE_USER, scope_id=uid)
        if deleted:
            await self._emit(
                "memory.deleted",
                user_id=uid,
                memory_ids=[mid],
                source="tool",
            )
            return f"已删除记忆 #{mid}。"
        return f"未找到属于当前用户的记忆 #{mid}。"

    # ============ Web 管理 API ============

    async def _api_graph(self, request: Any) -> dict:
        """记忆星图数据接口

        只读、无参数：星图是「总览」而非查询工具。想按关键词找记忆请用
        ``/memory search``（聊天侧）或页面顶部的搜索框（前端本地过滤）。
        """
        store = self._store
        if store is None:
            return {"nodes": [], "edges": [], "stats": {"total": 0, "shown": 0}}
        # 多取一些再交给 build_graph 截断，保证「前 N 条」是按显著度全局取的
        memories = await asyncio.to_thread(store.list_all, limit=MAX_NODES * 2)
        return await asyncio.to_thread(build_graph, memories, max_nodes=MAX_NODES)

    async def _api_list(self, request: Any) -> Any:
        store = self._store
        if store is None:
            return {"detail": "记忆插件未就绪"}, 503
        params = getattr(request, "query_params", {}) or {}
        raw_uid = str(params.get("user_id", "") or "").strip()
        raw_tier = str(params.get("tier", "") or "").strip().lower()
        q = str(params.get("q", "") or "").strip()
        try:
            limit = min(max(int(params.get("limit", 50) or 50), 1), 200)
        except (TypeError, ValueError):
            limit = 50
        tier_val = raw_tier if raw_tier in (TIER_LONG, TIER_PERMANENT) else None
        fetch_limit = min(500, limit * 4) if q else limit

        if raw_uid:
            uid = self._valid_user_id(raw_uid)
            if uid is None:
                return {"detail": "无效的 user_id"}, 400
            items = await asyncio.to_thread(
                store.list_memories,
                scope=SCOPE_USER,
                scope_id=uid,
                tier=tier_val,
                limit=fetch_limit,
            )
            stats = await asyncio.to_thread(store.stats, scope=SCOPE_USER, scope_id=uid)
        else:
            items = await asyncio.to_thread(store.list_all, tier=tier_val, limit=fetch_limit)
            stats = await asyncio.to_thread(store.stats_all)

        if q:
            q_lower = q.lower()
            items = [
                m
                for m in items
                if q_lower in m.content.lower() or q_lower in str(m.scope_id).lower()
            ]
        return {
            "items": [_memory_to_dict(m) for m in items[:limit]],
            "stats": stats,
        }

    async def _api_emotion(self, request: Any) -> Any:
        store = self._store
        if store is None:
            return {"detail": "记忆插件未就绪"}, 503
        params = getattr(request, "query_params", {}) or {}
        uid = self._valid_user_id(params.get("user_id"))
        if uid is None:
            return {"detail": "缺少有效 user_id"}, 400
        state = await self._current_emotion(store, uid)
        return {
            "user_id": str(uid),
            "enabled": self._settings.emotion,
            "state": _emotion_payload(state),
        }

    @staticmethod
    async def _parse_json_body(request: Any) -> dict[str, Any] | None:
        try:
            body = await request.json()
        except Exception:
            return None
        return body if isinstance(body, dict) else None

    async def _api_add(self, request: Any) -> Any:
        store = self._store
        if store is None:
            return {"detail": "记忆插件未就绪"}, 503
        body = await self._parse_json_body(request)
        if body is None:
            return {"detail": "无效的 JSON 请求体"}, 400
        uid = self._valid_user_id(body.get("user_id"))
        if uid is None:
            return {"detail": "缺少有效 user_id"}, 400
        content = str(body.get("content", "") or "").strip()
        if not content:
            return {"detail": "记忆内容不能为空"}, 400
        raw_tier = str(body.get("tier", TIER_LONG) or TIER_LONG).strip().lower()
        tier = TIER_PERMANENT if raw_tier == TIER_PERMANENT else TIER_LONG
        try:
            importance = float(body.get("importance", 0.8))
        except (TypeError, ValueError):
            importance = 0.8
        importance = max(0.0, min(1.0, importance))

        mem_id, created = await asyncio.to_thread(
            store.upsert,
            scope=SCOPE_USER,
            scope_id=uid,
            content=content,
            tier=tier,
            importance=importance,
            source="manual",
        )
        mem = await asyncio.to_thread(store.get, mem_id)
        await self._emit(
            "memory.saved",
            user_id=uid,
            memory_id=mem_id,
            tier=tier,
            source="manual",
            created=created,
        )
        return {
            "id": mem_id,
            "created": created,
            "memory": _memory_to_dict(mem) if mem is not None else None,
        }

    async def _api_tier(self, request: Any) -> Any:
        store = self._store
        if store is None:
            return {"detail": "记忆插件未就绪"}, 503
        body = await self._parse_json_body(request)
        if body is None:
            return {"detail": "无效的 JSON 请求体"}, 400
        uid = self._valid_user_id(body.get("user_id"))
        if uid is None:
            return {"detail": "缺少有效 user_id"}, 400
        try:
            mem_id = int(body.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return {"detail": "无效的记忆 ID"}, 400
        raw_tier = str(body.get("tier", "") or "").strip().lower()
        if raw_tier not in (TIER_LONG, TIER_PERMANENT):
            return {"detail": "tier 仅支持 long 或 permanent"}, 400
        ok = await asyncio.to_thread(
            store.set_tier, mem_id, raw_tier, scope=SCOPE_USER, scope_id=uid
        )
        if not ok:
            return {"detail": f"未找到记忆 #{mem_id}"}, 404
        mem = await asyncio.to_thread(store.get, mem_id)
        await self._emit(
            "memory.tier_changed",
            user_id=uid,
            memory_id=mem_id,
            tier=raw_tier,
        )
        return {
            "ok": True,
            "memory": _memory_to_dict(mem) if mem is not None else None,
        }

    async def _api_delete(self, request: Any) -> Any:
        store = self._store
        if store is None:
            return {"detail": "记忆插件未就绪"}, 503
        body = await self._parse_json_body(request)
        if body is None:
            return {"detail": "无效的 JSON 请求体"}, 400
        uid = self._valid_user_id(body.get("user_id"))
        if uid is None:
            return {"detail": "缺少有效 user_id"}, 400
        try:
            mem_id = int(body.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return {"detail": "无效的记忆 ID"}, 400
        deleted = await asyncio.to_thread(store.delete, [mem_id], scope=SCOPE_USER, scope_id=uid)
        if not deleted:
            return {"detail": f"未找到记忆 #{mem_id}"}, 404
        await self._emit(
            "memory.deleted",
            user_id=uid,
            memory_ids=[mem_id],
            source="web",
        )
        return {"ok": True, "deleted": deleted}

    async def _api_clear(self, request: Any) -> Any:
        store = self._store
        if store is None:
            return {"detail": "记忆插件未就绪"}, 503
        body = await self._parse_json_body(request)
        if body is None:
            return {"detail": "无效的 JSON 请求体"}, 400
        uid = self._valid_user_id(body.get("user_id"))
        if uid is None:
            return {"detail": "缺少有效 user_id"}, 400
        deleted, had_emotion = await self._clear_user_all(store, uid)
        return {"ok": True, "deleted": deleted, "emotion_reset": had_emotion}

    async def _api_evolve(self, request: Any) -> Any:
        if self._store is None:
            return {"detail": "记忆插件未就绪"}, 503
        return await self._evolve_now(consolidate_all=True)

    # ============ MemoryProvider 实现 ============

    async def augment_prompt(
        self,
        *,
        session_key: str,
        user_id: ScopeId,
        group_id: ScopeId,
        query: str,
        system_prompt: str,
    ) -> str:
        """召回记忆并追加到系统提示词末尾"""
        store = self._store
        uid = self._valid_user_id(user_id)
        if store is None or not self._is_runtime_active() or uid is None:
            return system_prompt

        # 情绪先于记忆处理：用户这句话本身就要影响**这一条**回复的语气。
        # 若放到 observe_turn（回复之后才执行），被指责的那句仍会得到乐呵呵的
        # 回答、下一句才变——那是明显的时序错误。
        system_prompt = await self._apply_emotion(uid, query, system_prompt)

        self._metrics_counts["recalls"] += 1
        memories = await asyncio.to_thread(
            store.recall,
            scope=SCOPE_USER,
            scope_id=uid,
            query=query,
            limit=self._settings.recall_limit,
        )
        if not memories:
            return system_prompt

        lines: list[str] = []
        used: list[Memory] = []
        budget = self._settings.max_inject_chars
        consumed = 0
        for m in memories:
            piece = f"- {m.content}"
            if consumed + len(piece) > budget:
                break
            lines.append(piece)
            used.append(m)
            consumed += len(piece)
        if not lines:
            return system_prompt

        # 真正被注入的才计入"命中"——没进提示词的记忆不该因为被检索到就变重要。
        # 强化在注入时就地生效（delta 小、靠多次累积）；不做「回复成功后再强化」
        # 的二段式——那需要跨协程记住本轮注入了哪些 id，而回复成败并不改变
        # 「这条记忆与当前话题相关」的事实。
        await asyncio.to_thread(store.reinforce, [m.id for m in used], delta=0.05)
        self._metrics_counts["injections"] += 1
        logger.debug(f"记忆注入: user_id={uid}, 条数={len(used)}, 字符={consumed}")
        return system_prompt + _INJECT_HEADER + "\n".join(lines)

    async def _apply_emotion(self, user_id: ScopeId, text: str, system_prompt: str) -> str:
        """按这条消息更新情绪，并把偏离基线的部分翻译成行为指令注入

        情绪是"当前状态"：读 → 反应（含惰性衰减）→ 落盘 → 注入。任何一步失败
        都只记日志并原样返回提示词——情绪是增强能力，不能因为它出错让用户收不到回复。
        """
        store = self._store
        if store is None or not self._settings.emotion:
            return system_prompt
        try:
            row = await asyncio.to_thread(store.get_emotion, scope_id=user_id)
            prev_state = emotion.from_row(row) if row else emotion.EmotionState()
            state = emotion.react(prev_state, text)
            await asyncio.to_thread(store.save_emotion, scope_id=user_id, row=emotion.to_row(state))
            if state.turns != prev_state.turns:
                await self._emit(
                    "memory.emotion_changed",
                    user_id=user_id,
                    **_emotion_payload(state),
                )
            instruction = emotion.instruct(state)
            if instruction:
                self._metrics_counts["emotion_injections"] += 1
            return system_prompt + instruction
        except Exception:
            logger.exception(f"情绪更新失败，跳过注入: user_id={user_id}")
            return system_prompt

    async def manage_history(
        self,
        *,
        session_key: str,
        messages: list[dict],
        max_messages: int,
        max_tokens: int,
        summary: SummaryPolicy,
        estimate,
    ) -> HistoryDecision:
        """短期记忆管理：条数裁剪 → 摘要压缩 → token 硬裁剪兜底"""
        store = self._store
        msgs = list(messages)
        dropped: list[dict] = []

        # 1) 条数上限
        if max_messages > 0 and len(msgs) > max_messages:
            dropped.extend(msgs[: len(msgs) - max_messages])
            msgs = msgs[-max_messages:]

        rewrite = False

        # 2) 超 token 预算时优先摘要压缩（是否启用由框架给出的策略决定）
        if max_tokens > 0 and len(msgs) > 2 and estimate(msgs) > max_tokens:
            if summary.enabled and store is not None:
                compressed = await self._compress(session_key, msgs, summary)
                if compressed is not None:
                    dropped.extend(msgs[: len(msgs) - (len(compressed) - 1)])
                    msgs = compressed
                    rewrite = True

        # 3) 仍然超预算 → 逐条丢最旧，但至少保留最近一轮（user + assistant）
        #    （把用户当前这句话丢了比超预算更糟）
        #
        #    有摘要时它固定在索引 0，丢弃位置因此从 1 开始——否则刚花一次模型
        #    调用换来的摘要会被自己这一步立刻扔掉，压缩完全白做。
        protected = 1 if rewrite and msgs and msgs[0].get("role") == "system" else 0
        if max_tokens > 0 and len(msgs) > 2:
            while len(msgs) > 2 and estimate(msgs) > max_tokens:
                dropped.append(msgs.pop(protected))

        # 4) 被丢掉的旧对话是新长期记忆的原料
        if dropped and store is not None and self._settings.extract:
            uid = self._valid_user_id(self._user_id_from_key(session_key))
            if uid is not None:
                await self._harvest(uid, dropped)

        return HistoryDecision(messages=msgs, rewrite=rewrite)

    async def observe_turn(
        self,
        *,
        session_key: str,
        user_id: ScopeId,
        group_id: ScopeId,
        user_text: str,
        assistant_text: str,
    ) -> None:
        """一轮对话结束后：提炼事实 + 节流演化"""
        store = self._store
        if store is None or not self._is_runtime_active():
            return

        await asyncio.to_thread(store.set_turn, session_key)

        uid = self._valid_user_id(user_id)
        if self._settings.extract and uid is not None:
            facts = extract_facts(user_text)
            for fact in facts:
                await self._remember(uid, fact)

        await self._maybe_evolve(uid)

    async def forget(self, *, session_key: str) -> None:
        """会话被清除：只清该会话的短期痕迹，长期/永久记忆是用户资产不动"""
        if self._store is not None:
            await asyncio.to_thread(self._store.forget_session, session_key)

    # ============ 内部：写入与演化 ============

    async def _remember(self, user_id: ScopeId, fact: Fact) -> None:
        store = self._store
        if store is None:
            return
        tier = TIER_PERMANENT if fact.permanent else TIER_LONG
        try:
            mem_id, created = await asyncio.to_thread(
                store.upsert,
                scope=SCOPE_USER,
                scope_id=user_id,
                content=fact.content,
                tier=tier,
                importance=fact.importance,
                source="auto",
            )
        except Exception:
            logger.exception(f"写入记忆失败: user_id={user_id}")
            return
        if created:
            self._metrics_counts["extractions"] += 1
            logger.info(f"新增记忆 #{mem_id}: {fact.content}（user={user_id}, tier={tier}）")
        await self._emit(
            "memory.saved",
            user_id=user_id,
            memory_id=mem_id,
            tier=tier,
            source="auto",
            created=created,
        )

    async def _harvest(self, user_id: ScopeId, dropped: list[dict]) -> None:
        """从被裁掉的旧对话里提炼长期记忆

        只取 user 侧内容：助手的话可能是模型编的，固化进长期记忆会越用越错。
        """
        if not user_id:
            return
        for msg in dropped:
            if msg.get("role") != "user":
                continue
            content = msg.get("content")
            if not isinstance(content, str) or not content:
                continue
            for fact in extract_facts(content):
                await self._remember(user_id, fact)

    async def _compress(
        self, session_key: str, msgs: list[dict], summary: SummaryPolicy
    ) -> list[dict] | None:
        """把较早的消息压成一条 system 摘要，保留最近 N 轮原文

        与旧实现的关键差异：调用的是 ``adapter.chat_detail`` 而非 ``chat()``，
        避免经由 LLMManager 主链路又触发一次裁剪/观察（递归）。
        """
        keep = max(2, int(summary.keep_recent_turns) * 2)
        if len(msgs) <= keep + 2:
            return None
        split = len(msgs) - keep
        # 对齐到 user 起始，别把一轮对话切成两半
        while split < len(msgs) - 2 and msgs[split].get("role") != "user":
            split += 1
        old_msgs, recent = msgs[:split], msgs[split:]
        if not old_msgs:
            return None

        lines: list[str] = []
        for m in old_msgs:
            content = m.get("content")
            if not isinstance(content, str):
                content = str(content) if content is not None else ""
            lines.append(f"{m.get('role', 'user')}: {content}")
        transcript = "\n".join(lines)
        prompt = (
            "请将以下对话历史压缩为一段简洁、客观的中文摘要，"
            "保留关键事实、结论与待办事项，不超过 300 字，直接输出摘要内容：\n\n"
            f"{transcript}"
        )

        adapter = getattr(self.llm, "adapter", None) if self.llm is not None else None
        if adapter is None:
            return None
        try:
            result = await adapter.chat_detail(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="你是对话摘要助手，只输出摘要本身，不要任何额外说明。",
                max_tokens=summary.summary_max_tokens,
                temperature=0.3,
            )
        except Exception:
            logger.exception(f"会话摘要失败，退回硬裁剪: key={session_key}")
            return None

        text = (result.content or "").strip()
        if not text:
            return None

        # 摘要用量入库，保持 source=summary 的既有口径（可被 usage 报表区分）
        usage = getattr(result, "usage", None)
        if self.db is not None and usage:
            try:
                await self.db.save_usage(
                    session_key=session_key,
                    user_id=self._user_id_from_key(session_key),
                    model=str(getattr(adapter, "model", "") or ""),
                    prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
                    completion_tokens=int(usage.get("completion_tokens", 0) or 0),
                    source="summary",
                )
            except Exception:
                logger.exception(f"摘要用量入库失败: key={session_key}")

        if self._store is not None:
            await asyncio.to_thread(self._store.set_digest, session_key, text)

        self._metrics_counts["summaries"] += 1
        logger.info(
            f"会话历史已摘要压缩: key={session_key}, "
            f"旧消息 {len(old_msgs)} 条 -> 摘要 1 条, 保留最近 {len(recent)} 条"
        )
        return [{"role": "system", "content": f"[对话摘要] {text}"}] + recent

    async def _evolve_now(
        self, user_id: ScopeId | None = None, *, consolidate_all: bool = False
    ) -> dict[str, int]:
        """立即执行一次演化（衰减 / 晋升 / 归并），供节流、定时任务与管理接口复用"""
        store = self._store
        if store is None:
            return {"decayed": 0, "forgotten": 0, "promoted": 0, "merged": 0}

        now = time.time()
        await asyncio.to_thread(store.set_meta, "last_evolve", str(now))
        try:
            decayed, forgotten = await asyncio.to_thread(
                store.decay,
                half_life_days=self._settings.decay_half_life_days,
                floor=self._settings.decay_floor,
            )
            promoted = 0
            if self._settings.auto_promote:
                promoted = await asyncio.to_thread(store.promote)
            merged = 0
            if consolidate_all:
                user_ids = await asyncio.to_thread(store.list_user_ids, scope=SCOPE_USER)
                for uid in user_ids:
                    merged += await asyncio.to_thread(
                        store.consolidate,
                        scope=SCOPE_USER,
                        scope_id=uid,
                        threshold=self._settings.merge_threshold,
                    )
            elif user_id is not None:
                merged = await asyncio.to_thread(
                    store.consolidate,
                    scope=SCOPE_USER,
                    scope_id=user_id,
                    threshold=self._settings.merge_threshold,
                )

            self._metrics_counts["evolutions"] += 1
            result = {
                "decayed": decayed,
                "forgotten": forgotten,
                "promoted": promoted,
                "merged": merged,
            }
            if decayed or forgotten or promoted or merged:
                logger.info(
                    f"记忆演化: 衰减 {decayed} 条 / 遗忘 {forgotten} 条 / "
                    f"晋升 {promoted} 条 / 归并 {merged} 条"
                )
                await self._emit("memory.evolved", **result)
            return result
        except Exception:
            logger.exception("记忆演化失败（不影响对话）")
            return {"decayed": 0, "forgotten": 0, "promoted": 0, "merged": 0}

    async def _scheduled_evolve(self) -> None:
        """定时后台演化（即使某段时间无对话，长期记忆也按半衰期衰减/归并）"""
        if not self._is_runtime_active():
            return
        await self._evolve_now(consolidate_all=True)

    async def _maybe_evolve(self, user_id: ScopeId | None) -> None:
        """按节流间隔执行衰减 / 晋升 / 归并（默认每小时一次）"""
        store = self._store
        if store is None:
            return
        now = time.time()
        try:
            last = float(await asyncio.to_thread(store.get_meta, "last_evolve", "0") or 0)
        except ValueError:
            last = 0.0
        if now - last < self._settings.evolve_interval_seconds:
            return
        await self._evolve_now(user_id=user_id, consolidate_all=False)

    # ============ 内部：工具 ============

    @staticmethod
    def _valid_user_id(user_id: ScopeId | None) -> ScopeId | None:
        """归一化 user_id；空值或 0 返回 None（兼容数字 ID 与非数字 OpenID）"""
        if user_id is None:
            return None
        sid = normalize_scope_id(user_id)
        if sid in (0, ""):
            return None
        return sid

    @staticmethod
    def _user_id_from_key(session_key: str) -> ScopeId:
        if ":" not in session_key:
            return 0
        raw = session_key.rsplit(":", 1)[-1].strip()
        if not raw:
            return 0
        return normalize_scope_id(raw)

    async def _clear_user_all(self, store: MemoryStore, uid: ScopeId) -> tuple[int, bool]:
        """清空指定用户的全部记忆与情绪，并广播清除事件"""
        n = await asyncio.to_thread(store.clear, scope=SCOPE_USER, scope_id=uid)
        had_emotion = (await asyncio.to_thread(store.get_emotion, scope_id=uid)) is not None
        if had_emotion:
            await asyncio.to_thread(store.clear_emotion, scope_id=uid)
        if n or had_emotion:
            await self._emit(
                "memory.cleared",
                user_id=uid,
                deleted=n,
                emotion_reset=had_emotion,
            )
        return n, had_emotion

    # ============ /memory 命令 ============

    async def _cmd_memory(self, ctx: MatcherContext) -> str:
        """``/memory`` 子命令分发（默认只操作自己的记忆）"""
        store = self._store
        if store is None:
            return "记忆功能尚未就绪（插件未完成加载）。"

        args = (ctx.args or "").strip()
        if not args:
            return await self._memory_overview(ctx, store)

        parts = args.split(maxsplit=1)
        action = parts[0].lower()
        rest = parts[1].strip() if len(parts) > 1 else ""
        if action == "purge":
            return await self._cmd_purge(ctx, store)
        uid = self._valid_user_id(ctx.user_id)
        if uid is None:
            return "无法识别你的用户标识，暂无法操作记忆。"

        if action in ("list", "列表"):
            return await self._cmd_list(store, uid, rest)
        if action in ("add", "添加"):
            return await self._cmd_add(store, uid, rest)
        if action in ("pin", "钉住"):
            return await self._cmd_pin(store, uid, rest)
        if action in ("unpin", "取消钉住"):
            return await self._cmd_unpin(store, uid, rest)
        if action in ("forget", "删除"):
            return await self._cmd_forget(store, uid, rest)
        if action in ("search", "搜索"):
            return await self._cmd_search(store, uid, rest)
        if action in ("stats", "统计"):
            return await self._cmd_stats(store, uid)
        if action in ("mood", "情绪"):
            return await self._cmd_mood(store, uid)
        if action in ("clear", "清空"):
            return await self._cmd_clear(store, uid)
        return (
            "记忆命令：\n"
            "/memory              查看概览\n"
            "/memory list [永久]  列出记忆\n"
            "/memory add <内容>   手动记一条\n"
            "/memory pin <#编号>  升为永久记忆\n"
            "/memory unpin <#编号> 取消永久\n"
            "/memory forget <#编号> 删除一条\n"
            "/memory search <关键词>\n"
            "/memory mood         查看当前情绪\n"
            "/memory clear        清空自己的全部记忆与情绪"
        )

    async def _memory_overview(self, ctx: MatcherContext, store: MemoryStore) -> str:
        uid = self._valid_user_id(ctx.user_id)
        if uid is None:
            return "无法识别你的用户标识，暂无法查看记忆。"
        st = await asyncio.to_thread(store.stats, scope=SCOPE_USER, scope_id=uid)
        return (
            f"记忆概览（你的）\n"
            f"- 长期记忆：{st['long']} 条\n"
            f"- 永久记忆：{st['permanent']} 条\n"
            f"- 平均显著度：{st['avg_importance']}\n"
            f"- 当前情绪：{emotion.describe(await self._current_emotion(store, uid))}\n"
            f"短期记忆即当前会话窗口，随会话自动压缩；发 /memory list 查看明细。"
        )

    @staticmethod
    def _fmt(m: Memory) -> str:
        tag = "永久" if m.is_permanent else "长期"
        return f"#{m.id} [{tag}] {m.content}（显著度 {m.importance:.2f} / 命中 {m.hits}）"

    async def _cmd_list(self, store: MemoryStore, uid: ScopeId, rest: str) -> str:
        tier = TIER_PERMANENT if rest.strip() in ("永久", "permanent") else None
        items = await asyncio.to_thread(
            store.list_memories, scope=SCOPE_USER, scope_id=uid, tier=tier, limit=30
        )
        if not items:
            return "你还没有任何记忆。说「记住……」或 /memory add <内容> 就能记下来。"
        return f"共 {len(items)} 条：\n" + "\n".join(self._fmt(m) for m in items)

    async def _cmd_add(self, store: MemoryStore, uid: ScopeId, rest: str) -> str:
        if not rest:
            return "格式：/memory add <要记住的内容>"
        mem_id, created = await asyncio.to_thread(
            store.upsert,
            scope=SCOPE_USER,
            scope_id=uid,
            content=rest,
            tier=TIER_LONG,
            importance=1.0,
            source="manual",
        )
        await self._emit(
            "memory.saved",
            user_id=uid,
            memory_id=mem_id,
            tier=TIER_LONG,
            source="manual",
            created=created,
        )
        if created:
            return f"已记住 #{mem_id}：{rest}"
        return f"这条我已经记着了（#{mem_id}），已提高它的重要度。"

    async def _cmd_pin(self, store: MemoryStore, uid: ScopeId, rest: str) -> str:
        """钉住：编号 → 升为永久；纯文本 → 直接写入一条永久记忆"""
        if not rest:
            return "格式：/memory pin <#编号> 或 /memory pin <要永久记住的内容>"
        mem_id = self._parse_id(rest)
        if mem_id is not None:
            ok = await asyncio.to_thread(
                store.set_tier, mem_id, TIER_PERMANENT, scope=SCOPE_USER, scope_id=uid
            )
            if not ok:
                return f"没找到 #{mem_id}。"
            await self._emit(
                "memory.tier_changed",
                user_id=uid,
                memory_id=mem_id,
                tier=TIER_PERMANENT,
            )
            return f"已把 #{mem_id} 设为永久记忆（不再随时间淡忘）。"
        new_id, created = await asyncio.to_thread(
            store.upsert,
            scope=SCOPE_USER,
            scope_id=uid,
            content=rest,
            tier=TIER_PERMANENT,
            importance=1.0,
            source="manual",
        )
        await self._emit(
            "memory.saved",
            user_id=uid,
            memory_id=new_id,
            tier=TIER_PERMANENT,
            source="manual",
            created=created,
        )
        return f"已永久记住 #{new_id}：{rest}" if created else f"这条已在永久记忆里（#{new_id}）。"

    async def _cmd_unpin(self, store: MemoryStore, uid: ScopeId, rest: str) -> str:
        mem_id = self._parse_id(rest)
        if mem_id is None:
            return "格式：/memory unpin <#编号>"
        ok = await asyncio.to_thread(
            store.set_tier, mem_id, TIER_LONG, scope=SCOPE_USER, scope_id=uid
        )
        if not ok:
            return f"没找到 #{mem_id}。"
        await self._emit(
            "memory.tier_changed",
            user_id=uid,
            memory_id=mem_id,
            tier=TIER_LONG,
        )
        return f"已把 #{mem_id} 降为长期记忆（此后会随时间淡忘）。"

    async def _cmd_forget(self, store: MemoryStore, uid: ScopeId, rest: str) -> str:
        mem_id = self._parse_id(rest)
        if mem_id is None:
            return "格式：/memory forget <#编号>（编号见 /memory list）"
        n = await asyncio.to_thread(store.delete, [mem_id], scope=SCOPE_USER, scope_id=uid)
        if n:
            await self._emit(
                "memory.deleted",
                user_id=uid,
                memory_ids=[mem_id],
                source="command",
            )
        return f"已忘记 #{mem_id}。" if n else f"没找到 #{mem_id}。"

    async def _cmd_search(self, store: MemoryStore, uid: ScopeId, rest: str) -> str:
        if not rest:
            return "格式：/memory search <关键词>"
        items = await asyncio.to_thread(
            store.recall, scope=SCOPE_USER, scope_id=uid, query=rest, limit=10
        )
        # 搜索语义与召回不同：召回会无条件带上永久/高显著度记忆（对话时宁可多带
        # 几条），而用户主动搜索时期望的是"真的匹配"，所以这里按相关性再过滤一遍。
        items = [m for m in items if similarity(rest, m.content) > 0]
        if not items:
            return "没有相关记忆。"
        return f"命中 {len(items)} 条：\n" + "\n".join(self._fmt(m) for m in items)

    async def _current_emotion(self, store: MemoryStore, uid: ScopeId) -> emotion.EmotionState:
        """读当前情绪（无记录用基线；展示前先做一次惰性衰减）"""
        row = await asyncio.to_thread(store.get_emotion, scope_id=uid)
        state = emotion.from_row(row) if row else emotion.EmotionState()
        return emotion.decay(state, time.time()) if state.updated_at else state

    async def _cmd_mood(self, store: MemoryStore, uid: ScopeId) -> str:
        state = await self._current_emotion(store, uid)
        return (
            "当前情绪（对你的）\n"
            f"- 心情：{state.mood:+.2f}（-1 低落 .. +1 愉快）\n"
            f"- 精神：{state.energy:+.2f}（-1 疲惫 .. +1 有劲）\n"
            f"- 亲近：{state.affinity:.2f}（0 生疏 .. 1 亲昵）\n"
            f"- 耐心：{state.patience:.2f}（0 不耐烦 .. 1 有耐心）\n"
            f"一句话：{emotion.describe(state)}\n"
            "情绪只影响语气与详略，不影响回答内容。/memory clear 可连同情绪一起重置。"
        )

    async def _cmd_stats(self, store: MemoryStore, uid: ScopeId) -> str:
        st = await asyncio.to_thread(store.stats, scope=SCOPE_USER, scope_id=uid)
        return (
            f"长期 {st['long']} 条 / 永久 {st['permanent']} 条 / "
            f"合计 {st['total']} 条，平均显著度 {st['avg_importance']}。"
        )

    async def _cmd_clear(self, store: MemoryStore, uid: ScopeId) -> str:
        # 情绪不是记忆，但"清空关于我的一切"理应连它一起重置——
        # 否则用户删完记忆后仍被按旧关系对待，会觉得"没删干净"
        n, had_emotion = await self._clear_user_all(store, uid)
        if not n and not had_emotion:
            return "你本来就没有记忆。"
        extra = "，并重置了对你的情绪" if had_emotion else ""
        return f"已清空你的 {n} 条记忆（含永久记忆）{extra}。"

    async def _cmd_purge(self, ctx: MatcherContext, store: MemoryStore) -> str:
        """清空所有人的记忆 —— 破坏性操作，仅超管可用"""
        bot = self.bot
        cfg_bot = getattr(getattr(bot, "config", None), "bot", None)
        admins = {str(a) for a in (getattr(cfg_bot, "admin_set", set()) or set())}
        if str(ctx.user_id or "") not in admins:
            return "仅超级管理员可执行 /memory purge。"
        n = await asyncio.to_thread(store.purge_all)
        await self._emit("memory.cleared", user_id=None, deleted=n, purge_all=True)
        return f"已清空全部记忆（{n} 条）。"

    @staticmethod
    def _parse_id(text: str) -> int | None:
        """解析 ``#12`` / ``12`` 形式的编号"""
        raw = text.strip().lstrip("#")
        return int(raw) if raw.isdigit() else None


__all__ = ["MemoryPlugin", "MemorySettings"]
