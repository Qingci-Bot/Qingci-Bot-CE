# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""运行指标导出 — Prometheus 文本格式（零依赖）

设计约束
--------
- **不查数据库**：``/metrics`` 通常被 15s~60s 间隔高频抓取，任何 DB 查询都会
  给 SQLite 叠加无谓读压力。这里只读进程内状态（计数器 / 队列长度 / 插件指标）。
- **不引入 prometheus_client**：只需要文本格式的子集（counter/gauge + 标签），
  手写约 100 行即可，避免为一个端点增加依赖与启动开销。
- **失败不抛异常**：指标采集绝不能影响被采集的进程，单个指标取值失败时跳过该项。

暴露内容见 ``render_metrics``。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .core.bot import QingciBot

logger = logging.getLogger("qingci-bot.metrics")

# Prometheus 文本格式版本（Content-Type 中声明）
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def _escape_label(value: Any) -> str:
    """转义标签值：反斜杠、双引号、换行"""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _fmt(value: float) -> str:
    """数值格式化：整数不带小数点，浮点保留 3 位"""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    return f"{float(value):.3f}"


class _Collector:
    """按 Prometheus 文本格式累积指标（HELP/TYPE 每组只输出一次）"""

    def __init__(self) -> None:
        self._lines: list[str] = []
        self._declared: set[str] = set()

    def _declare(self, name: str, help_text: str, type_: str) -> None:
        if name in self._declared:
            return
        self._declared.add(name)
        self._lines.append(f"# HELP {name} {help_text}")
        self._lines.append(f"# TYPE {name} {type_}")

    def gauge(self, name: str, value: float, help_text: str, labels: dict | None = None) -> None:
        self._declare(name, help_text, "gauge")
        self._lines.append(f"{name}{self._labels(labels)} {_fmt(value)}")

    def counter(self, name: str, value: float, help_text: str, labels: dict | None = None) -> None:
        self._declare(name, help_text, "counter")
        self._lines.append(f"{name}{self._labels(labels)} {_fmt(value)}")

    @staticmethod
    def _labels(labels: dict | None) -> str:
        if not labels:
            return ""
        body = ",".join(f'{k}="{_escape_label(v)}"' for k, v in labels.items())
        return "{" + body + "}"

    def render(self) -> str:
        return "\n".join(self._lines) + "\n"


def render_metrics(bot: QingciBot | None) -> str:
    """渲染全部指标（bot 为 None 时只输出 up=0，供进程存活探测）"""
    from . import __version__

    c = _Collector()
    c.gauge("qingci_bot_up", 1 if bot is not None else 0, "进程存活（1=已装配 Bot 实例）")
    c.gauge(
        "qingci_bot_info",
        1,
        "构建信息（version 标签）",
        {"version": __version__},
    )

    if bot is None:
        return c.render()

    # ---- 运行状态 ----
    c.gauge("qingci_bot_running", getattr(bot, "is_running", False), "Bot 是否处于运行状态")
    connected = False
    connection = getattr(bot, "connection", None)
    if connection is not None:
        connected = bool(getattr(connection, "is_connected", False))
    c.gauge("qingci_bot_connected", connected, "协议端连接是否就绪")
    c.gauge("qingci_bot_uptime_seconds", getattr(bot, "uptime_seconds", 0.0), "运行时长（秒）")

    # ---- 事件处理 ----
    c.gauge(
        "qingci_bot_events_pending",
        getattr(bot, "pending_event_count", 0),
        "排队 + 执行中的事件数",
    )
    c.counter(
        "qingci_bot_events_dropped_total",
        getattr(bot, "dropped_events_total", 0),
        "因积压超限被丢弃的事件总数",
    )
    c.gauge(
        "qingci_bot_event_concurrency_limit",
        getattr(bot, "event_concurrency_limit", 0),
        "事件并发上限（bot.event_concurrency）",
    )

    # ---- 消息写入缓冲 ----
    db = getattr(bot, "db", None)
    if db is not None:
        c.gauge(
            "qingci_bot_message_buffer_pending",
            getattr(db, "pending_messages", 0),
            "待落库消息数（write-behind 缓冲）",
        )
        c.counter(
            "qingci_bot_message_buffer_dropped_total",
            getattr(db, "dropped_messages", 0),
            "因缓冲溢出被丢弃的消息总数",
        )

    # ---- 插件与 Matcher ----
    manager = getattr(bot, "plugin_manager", None)
    if manager is not None:
        plugins = getattr(manager, "plugins", {}) or {}
        loaded = 0
        disabled = 0
        for plugin in plugins.values():
            # PluginStatus.LOADED 的值为 "loaded"；直接比字符串避免循环导入
            status = getattr(plugin, "status", "")
            if status == "loaded":
                loaded += 1
            elif status == "disabled":
                disabled += 1
        c.gauge("qingci_bot_plugins_loaded", loaded, "已加载插件数")
        c.gauge("qingci_bot_plugins_disabled", disabled, "已禁用插件数")

        for name in plugins:
            try:
                metrics = manager.get_metrics(name) or []
            except Exception:
                # 单个插件的指标异常不影响整体导出
                logger.debug(f"采集插件 {name} 指标失败", exc_info=True)
                continue
            for item in metrics:
                labels = {"plugin": name, "matcher": item.get("handler", "unknown")}
                c.counter(
                    "qingci_bot_matcher_calls_total",
                    item.get("call_count", 0),
                    "Matcher 调用次数",
                    labels,
                )
                c.counter(
                    "qingci_bot_matcher_errors_total",
                    item.get("error_count", 0),
                    "Matcher 执行异常次数",
                    labels,
                )
                c.counter(
                    "qingci_bot_matcher_slow_total",
                    item.get("slow_count", 0),
                    "Matcher 慢调用次数（超过 log.slow_handler_threshold_ms）",
                    labels,
                )
                c.gauge(
                    "qingci_bot_matcher_avg_duration_ms",
                    item.get("avg_time_ms", 0.0),
                    "Matcher 平均耗时（毫秒）",
                    labels,
                )

    # ---- 记忆系统（仅读进程内计数器，不查 DB） ----
    llm = getattr(bot, "llm", None)
    provider = getattr(llm, "memory", None) if llm is not None else None
    if provider is not None:
        provider_name = str(getattr(provider, "name", type(provider).__name__) or "unknown")
        runtime_fn = getattr(provider, "runtime_metrics", None)
        runtime_data: dict[str, Any] = {}
        if callable(runtime_fn):
            try:
                res = runtime_fn()
                if isinstance(res, dict):
                    runtime_data = res
            except Exception:
                logger.debug("采集记忆插件运行指标失败", exc_info=True)
        is_active = provider_name != "fallback" and bool(runtime_data.get("active", True))
        c.gauge(
            "qingci_bot_memory_provider_active",
            1 if is_active else 0,
            "记忆提供方是否处于激活状态（1=已挂载非兜底提供方，0=兜底/禁用）",
            {"provider": provider_name},
        )
        if runtime_data:
            for key, metric_name, help_text in (
                ("recalls", "qingci_bot_memory_recalls_total", "记忆召回次数"),
                ("injections", "qingci_bot_memory_injections_total", "记忆成功注入提示词次数"),
                (
                    "emotion_injections",
                    "qingci_bot_memory_emotion_injections_total",
                    "情绪指令注入提示词次数",
                ),
                ("extractions", "qingci_bot_memory_extractions_total", "自动提炼新增记忆次数"),
                ("summaries", "qingci_bot_memory_summaries_total", "短期会话摘要压缩次数"),
                ("tool_calls", "qingci_bot_memory_tool_calls_total", "LLM 记忆工具调用次数"),
            ):
                c.counter(metric_name, int(runtime_data.get(key, 0) or 0), help_text)

    # ---- 内置能力状态（仅读内存状态，不查 DB） ----
    def _plugin_summary(plugin_name: str) -> dict[str, Any] | None:
        if manager is None or not hasattr(manager, "get"):
            return None
        try:
            plugin = manager.get(plugin_name)
            fn = getattr(plugin, "get_status_summary", None) if plugin is not None else None
            if callable(fn):
                res = fn()
                return res if isinstance(res, dict) else None
        except Exception:
            logger.debug(f"采集插件 {plugin_name} 能力指标失败", exc_info=True)
        return None

    bot_cfg = getattr(bot, "config", None)
    store = getattr(bot, "knowledge_store", None)
    kb_st = _plugin_summary("knowledge")
    if kb_st is not None:
        rag_active = bool(kb_st.get("active", False))
        rag_chunks = int(kb_st.get("chunks", 0) or 0)
    else:
        rag_cfg = getattr(bot_cfg, "rag", None)
        rag_active = bool(
            rag_cfg is not None and getattr(rag_cfg, "enabled", False) and store is not None
        )
        rag_chunks = int(getattr(store, "chunk_count", 0) or 0) if store is not None else 0
    c.gauge("qingci_bot_rag_active", 1 if rag_active else 0, "知识库（RAG）是否激活")
    c.gauge("qingci_bot_rag_chunks", rag_chunks, "知识库已索引分块数")

    voice_st = _plugin_summary("voice")
    if voice_st is not None:
        voice_active = bool(voice_st.get("active", False))
    else:
        v_cfg = getattr(bot_cfg, "voice", None)
        voice_active = bool(
            v_cfg is not None
            and getattr(v_cfg, "enabled", False)
            and (
                getattr(getattr(v_cfg, "stt", None), "enabled", False)
                or getattr(getattr(v_cfg, "tts", None), "enabled", False)
            )
        )
    c.gauge("qingci_bot_voice_active", 1 if voice_active else 0, "语音收发服务是否激活")

    img_st = _plugin_summary("imagegen")
    if img_st is not None:
        img_active = bool(img_st.get("active", False))
    else:
        img_cfg = getattr(bot_cfg, "image", None)
        img_active = bool(img_cfg is not None and getattr(img_cfg, "enabled", False))
    c.gauge("qingci_bot_imagegen_active", 1 if img_active else 0, "AI 绘图服务是否激活")

    rem_st = _plugin_summary("reminder")
    rem_active = bool(rem_st.get("active", False)) if rem_st is not None else False
    rem_pending = int(rem_st.get("pending", 0) or 0) if rem_st is not None else 0
    c.gauge("qingci_bot_reminder_active", 1 if rem_active else 0, "定时提醒服务是否激活")
    c.gauge("qingci_bot_reminder_pending", rem_pending, "待触发的定时提醒数")

    return c.render()
