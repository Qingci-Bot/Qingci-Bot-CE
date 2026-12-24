# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置定时提醒插件 - /remind（自然语言/命令设定一次性与周期提醒）

特性：
- 独立 SQLite 持久化（data_dir/reminders.db），重启自动恢复未到期提醒
- 离线容忍期内到期的提醒自动补发；超期标记 failed
- LLM Function Calling 工具（reminder_create / reminder_list / reminder_cancel），
  严格按当前 ChatCallContext 用户隔离，不向模型暴露 user_id / group_id
- 导出跨插件服务（create / list / cancel / stats）与发布 EventBus 事件（reminder.*）
- 自带零外部依赖 Web 管理页与 5 个鉴权插件 Web API
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from qingci_plugin_sdk.segments import MessageSegment

from ....core.tasks import spawn_background_task
from ....llm.tools import ToolRegistry, get_current_chat_context
from ...base import PluginBase
from ...matcher import MatcherContext, on_command
from ...permission import EVERYONE
from ...subcommands import with_subcommands
from .parser import ParsedSchedule, parse_reminder_time
from .store import ReminderStore

logger = logging.getLogger("qingci-bot.plugin.reminder")


class _ReminderConfig(BaseModel):
    """定时提醒插件配置（映射到 config.yaml 的 plugins.reminder）"""

    enabled: bool = Field(default=True, description="是否启用定时提醒功能与对话工具")
    max_per_user: int = Field(
        default=20, ge=1, le=200, description="单个用户同时保留的待触发提醒上限"
    )
    missed_grace_minutes: int = Field(
        default=60,
        ge=0,
        le=1440,
        description="Bot 离线期间错过的一次性提醒补发容忍分钟数（0 表示不补发）",
    )


def _target_id_value(raw: str) -> int | str:
    text = str(raw or "").strip()
    if text.isdigit():
        return int(text)
    return text


def _format_reminder_line(row: dict[str, Any]) -> str:
    when = row.get("run_at") if row.get("kind") == "once" else f"cron:{row.get('cron_expr')}"
    if row.get("kind") == "once" and when:
        when = str(when)[:19].replace("T", " ")
    scope = f"群 {row['group_id']}" if row.get("message_type") == "group" else "私聊"
    return f"#{row['id']} [{scope}] {when} — {row.get('content', '')}"


class ReminderPlugin(PluginBase):
    """定时提醒插件（Matcher + Tool + Scheduler + WebUI + Exports + EventBus）"""

    name = "reminder"
    category = "工具"
    version = "1.0.0"
    author = "Qingci-Bot CE"
    description = "定时提醒：支持自然语言与 /remind 设定一次性/周期主动推送"
    Config = _ReminderConfig

    def __init__(self) -> None:
        super().__init__()
        self._store: ReminderStore | None = None
        self._settings: _ReminderConfig = _ReminderConfig()
        self._runtime_disabled: bool = False
        self._registered_tools: dict[str, Callable[..., Any]] = {}
        self._scheduler_owner: str = f"{self.name}@{id(self)}"
        self._pending_count: int = 0

    # ============ 配置与运行态 ============

    def _refresh_settings(self) -> None:
        cfg = self.plugin_config
        if isinstance(cfg, _ReminderConfig):
            self._settings = cfg
            return
        if isinstance(cfg, dict):
            try:
                self._settings = _ReminderConfig(**cfg)
                return
            except Exception:
                logger.warning("plugins.reminder 配置校验失败，回退默认配置", exc_info=True)
        self._settings = _ReminderConfig()

    def _is_active(self) -> bool:
        return bool(self.enabled and not self._runtime_disabled and self._settings.enabled)

    def _resolve_tool_registry(self) -> ToolRegistry | None:
        registry = self.tool_registry
        if registry is None and self.bot is not None:
            registry = getattr(self.bot, "tool_registry", None)
        if registry is None and self.llm is not None:
            registry = getattr(self.llm, "tool_registry", None)
        return registry

    def _resolve_scheduler(self) -> Any:
        if self.scheduler is not None:
            return self.scheduler
        if self.bot is not None:
            return getattr(self.bot, "scheduler", None)
        return None

    async def _publish(self, event_type: str, **data: Any) -> None:
        bus = self.event_bus
        if bus is None and self.bot is not None:
            bus = getattr(self.bot, "event_bus", None)
        if bus is None:
            return
        try:
            await bus.publish(event_type, **data)
        except Exception:
            logger.debug(f"发布提醒事件 {event_type} 失败", exc_info=True)

    def get_status_summary(self) -> dict[str, Any]:
        """返回定时提醒运行摘要（纯内存读取，零 DB 查询）"""
        return {
            "enabled": self.enabled,
            "active": self._is_active(),
            "pending": self._pending_count,
        }

    # ============ 工具与调度同步 ============

    def _sync_runtime_bindings(self) -> None:
        if self._is_active():
            self._register_llm_tools()
        else:
            self._unregister_llm_tools()

    def _register_llm_tools(self) -> None:
        registry = self._resolve_tool_registry()
        if registry is None:
            return
        specs: list[tuple[str, str, dict[str, Any], Callable[..., Any]]] = [
            (
                "reminder_create",
                (
                    "为当前对话用户创建定时提醒（支持一次性或周期性）。"
                    "当用户说“10分钟后提醒我… / 明天下午3点叫我… / 每天早上8点半提醒我…”时调用。"
                ),
                {
                    "type": "object",
                    "properties": {
                        "when": {
                            "type": "string",
                            "description": "时间表达式，如 10分钟后、2026-12-25 09:00、明天下午3点半、每天 08:30、每周一 09:00",
                        },
                        "content": {
                            "type": "string",
                            "description": "到点需要提醒用户的具体内容",
                        },
                    },
                    "required": ["when", "content"],
                },
                self._tool_reminder_create,
            ),
            (
                "reminder_list",
                "列出当前对话用户待触发的所有定时提醒。",
                {"type": "object", "properties": {}},
                self._tool_reminder_list,
            ),
            (
                "reminder_cancel",
                "取消当前对话用户指定的待触发提醒（仅限本人创建）。",
                {
                    "type": "object",
                    "properties": {
                        "reminder_id": {
                            "type": "integer",
                            "description": "要取消的提醒编号",
                        }
                    },
                    "required": ["reminder_id"],
                },
                self._tool_reminder_cancel,
            ),
        ]
        for tool_name, desc, params, handler in specs:
            try:
                registry.register(
                    name=tool_name,
                    description=desc,
                    parameters=params,
                    handler=handler,
                    replace=True,
                )
                self._registered_tools[tool_name] = handler
            except Exception:
                logger.exception(f"注册提醒工具 {tool_name} 失败")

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
                    logger.debug(f"注销提醒工具 {tool_name} 失败", exc_info=True)
        self._registered_tools.clear()

    def _schedule_row(self, row: dict[str, Any]) -> None:
        scheduler = self._resolve_scheduler()
        if scheduler is None:
            return
        rid = int(row["id"])
        job_id = f"r-{rid}"
        kind = row.get("kind")

        async def _job() -> None:
            await self._fire_reminder(rid)

        try:
            if kind == "once":
                run_at_str = str(row.get("run_at") or "")
                run_dt = datetime.fromisoformat(run_at_str)
                scheduler.add_job(
                    _job,
                    "date",
                    job_id=job_id,
                    owner=self._scheduler_owner,
                    run_date=run_dt,
                )
            elif kind == "cron":
                parts = str(row.get("cron_expr") or "").split()
                if len(parts) != 5:
                    logger.warning(f"提醒 #{rid} cron 表达式无效: {row.get('cron_expr')!r}")
                    return
                minute, hour, day, month, dow = parts
                scheduler.add_job(
                    _job,
                    "cron",
                    job_id=job_id,
                    owner=self._scheduler_owner,
                    minute=minute,
                    hour=hour,
                    day=day,
                    month=month,
                    day_of_week=dow,
                )
        except Exception:
            logger.exception(f"调度提醒 #{rid} 失败")

    def _unschedule_job(self, reminder_id: int) -> None:
        scheduler = self._resolve_scheduler()
        if scheduler is None:
            return
        full_id = f"{self._scheduler_owner}:r-{reminder_id}"
        try:
            for job in list(scheduler.get_jobs()):
                if getattr(job, "id", "") == full_id and hasattr(job, "remove"):
                    job.remove()
            deferred = getattr(scheduler, "_deferred", None)
            if isinstance(deferred, dict):
                deferred.pop(full_id, None)
            paused = getattr(scheduler, "_paused_deferred", None)
            if isinstance(paused, dict):
                paused.pop(full_id, None)
        except Exception:
            logger.debug(f"移除提醒任务 #{reminder_id} 失败", exc_info=True)

    async def _restore_pending_jobs(self) -> None:
        if self._store is None:
            return
        rows = await asyncio.to_thread(self._store.list_reminders, status="pending", limit=500)
        now = datetime.now().astimezone()
        grace = timedelta(minutes=max(0, int(self._settings.missed_grace_minutes)))
        for row in rows:
            rid = int(row["id"])
            if row.get("kind") == "once":
                run_at_str = str(row.get("run_at") or "")
                try:
                    run_dt = datetime.fromisoformat(run_at_str)
                    if run_dt.tzinfo is None:
                        run_dt = run_dt.astimezone()
                except ValueError:
                    await asyncio.to_thread(
                        self._store.mark_triggered, rid, done=True, error="run_at 时间格式损坏"
                    )
                    continue
                if run_dt <= now:
                    if grace.total_seconds() > 0 and (now - run_dt) <= grace:
                        spawn_background_task(
                            self._fire_reminder(rid, missed=True),
                            name=f"reminder-missed-{rid}",
                        )
                    else:
                        await asyncio.to_thread(
                            self._store.mark_triggered,
                            rid,
                            done=True,
                            error="离线期间已超过补发容忍期",
                        )
                    continue
            self._schedule_row(row)
        self._pending_count = await asyncio.to_thread(self._store.count_pending)

    async def _refresh_pending_count(self) -> int:
        if self._store is None:
            self._pending_count = 0
            return 0
        self._pending_count = await asyncio.to_thread(self._store.count_pending)
        return self._pending_count

    # ============ 生命周期 ============

    async def on_load(self) -> None:
        self._refresh_settings()
        self._runtime_disabled = False
        self._store = ReminderStore(self.data_dir / "reminders.db")

        self.export("create", self.service_create)
        self.export("list", self.service_list)
        self.export("cancel", self.service_cancel)
        self.export("stats", self.get_status_summary)

        if self._is_active():
            await self._restore_pending_jobs()
        else:
            await self._refresh_pending_count()
        self._sync_runtime_bindings()

        if self.matchers is None:
            self.matchers = []
        self.matchers.append(
            with_subcommands(
                on_command(
                    ("remind", "提醒"),
                    permission=EVERYONE,
                    priority=1,
                    block=True,
                    description="定时提醒（一次性 / 周期）",
                )(self._cmd_remind),
                {
                    "<时间> <内容>": "设定提醒（如：/remind 10分钟后 喝水）",
                    "list": "查看自己的待触发提醒",
                    "cancel <编号>": "取消指定的提醒",
                },
            )
        )

        self.register_page(
            "定时提醒",
            icon="⏰",
            static_dir=str(Path(__file__).parent / "web"),
        )
        self.register_api("status", self._api_status, description="定时提醒状态摘要")
        self.register_api("list", self._api_list, description="列出提醒记录")
        self.register_api("add", self._api_add, methods=["POST"], description="新建提醒")
        self.register_api("cancel", self._api_cancel, methods=["POST"], description="取消提醒")
        self.register_api("delete", self._api_delete, methods=["POST"], description="删除提醒")
        logger.info(f"定时提醒插件已加载（待触发 {self._pending_count} 条）")

    async def on_unload(self) -> None:
        self._unregister_llm_tools()
        scheduler = self._resolve_scheduler()
        if scheduler is not None:
            try:
                scheduler.remove_jobs_by_owner(self._scheduler_owner)
            except Exception:
                logger.debug("清理提醒调度任务失败", exc_info=True)
        if self._store is not None:
            self._store.close()
            self._store = None
        logger.info("定时提醒插件已卸载")

    async def on_disable(self) -> None:
        self._runtime_disabled = True
        self._unregister_llm_tools()
        scheduler = self._resolve_scheduler()
        if scheduler is not None and hasattr(scheduler, "pause_jobs_by_owner"):
            try:
                scheduler.pause_jobs_by_owner(self._scheduler_owner)
            except Exception:
                logger.debug("暂停提醒任务失败", exc_info=True)
        logger.info("定时提醒插件已禁用")

    async def on_enable(self) -> None:
        self._runtime_disabled = False
        scheduler = self._resolve_scheduler()
        if scheduler is not None and hasattr(scheduler, "resume_jobs_by_owner"):
            try:
                scheduler.resume_jobs_by_owner(self._scheduler_owner)
            except Exception:
                logger.debug("恢复提醒任务失败", exc_info=True)
        self._sync_runtime_bindings()
        logger.info("定时提醒插件已启用")

    async def on_config_update(self) -> None:
        self._refresh_settings()
        self._sync_runtime_bindings()

    # ============ 核心业务：创建、发送、取消 ============

    async def _send_reminder_message(self, row: dict[str, Any], *, missed: bool = False) -> None:
        if self.bot is None:
            raise RuntimeError("Bot 实例未就绪")
        platform = str(row.get("platform") or "")
        platforms = getattr(self.bot, "platforms", None) or {}
        conn = platforms.get(platform) or getattr(self.bot, "connection", None) or self.connection
        if conn is None:
            raise RuntimeError("无可用平台连接")

        mtype = str(row.get("message_type") or "private")
        raw_target = row["group_id"] if mtype == "group" and row.get("group_id") else row["user_id"]
        target_id = _target_id_value(str(raw_target))
        prefix = "提醒（离线期间到期补发）：" if missed else "提醒："
        body = f"{prefix}{row.get('content', '')}"
        if mtype == "group":
            message: str | list = [
                MessageSegment.mention(str(row["user_id"])),
                MessageSegment.text(f" {body}"),
            ]
        else:
            message = body
        await conn.send_msg(mtype, target_id, message)

    async def _fire_reminder(self, reminder_id: int, *, missed: bool = False) -> None:
        if self._store is None:
            return
        row = await asyncio.to_thread(self._store.get, reminder_id)
        if row is None or row.get("status") != "pending":
            return
        is_once = row.get("kind") == "once"
        try:
            await self._send_reminder_message(row, missed=missed)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            logger.exception(f"发送提醒 #{reminder_id} 失败")
            await asyncio.to_thread(
                self._store.mark_triggered, reminder_id, done=is_once, error=err
            )
            await self._refresh_pending_count()
            await self._publish("reminder.failed", id=reminder_id, error=err)
            return

        await asyncio.to_thread(self._store.mark_triggered, reminder_id, done=is_once)
        await self._refresh_pending_count()
        await self._publish(
            "reminder.triggered",
            id=reminder_id,
            user_id=row["user_id"],
            kind=row["kind"],
            missed=missed,
        )

    async def service_create(
        self,
        *,
        user_id: int | str,
        when: str,
        content: str,
        group_id: int | str = "",
        message_type: str = "private",
        platform: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if self._store is None:
            raise RuntimeError("提醒存储未初始化")
        if not self._is_active():
            raise RuntimeError("定时提醒功能未启用")
        text = (content or "").strip()
        if not text:
            raise ValueError("提醒内容不能为空")
        parsed: ParsedSchedule = parse_reminder_time(when, now=now)
        current_count = await asyncio.to_thread(self._store.count_pending, user_id=user_id)
        if current_count >= self._settings.max_per_user:
            raise ValueError(f"已达到单用户待触发提醒上限（{self._settings.max_per_user} 条）")

        run_at_iso = parsed.run_at.isoformat() if parsed.run_at is not None else ""
        row = await asyncio.to_thread(
            self._store.create,
            user_id=user_id,
            group_id=group_id,
            message_type=message_type,
            platform=platform,
            content=text,
            kind=parsed.kind,
            run_at=run_at_iso,
            cron_expr=parsed.cron_expr,
        )
        self._schedule_row(row)
        await self._refresh_pending_count()
        await self._publish(
            "reminder.created",
            id=row["id"],
            user_id=row["user_id"],
            kind=row["kind"],
            label=parsed.label,
        )
        return {**row, "label": parsed.label}

    async def service_list(
        self,
        *,
        user_id: int | str | None = None,
        status: str | None = "pending",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if self._store is None:
            return []
        return await asyncio.to_thread(
            self._store.list_reminders, user_id=user_id, status=status, limit=limit
        )

    async def service_cancel(self, reminder_id: int, *, user_id: int | str | None = None) -> bool:
        if self._store is None:
            return False
        ok = await asyncio.to_thread(self._store.cancel, int(reminder_id), user_id=user_id)
        if ok:
            self._unschedule_job(int(reminder_id))
            await self._refresh_pending_count()
            await self._publish("reminder.cancelled", id=int(reminder_id), user_id=user_id)
        return ok

    # ============ LLM Function Calling 工具（严格按上下文用户隔离） ============

    async def _tool_reminder_create(self, when: str, content: str) -> str:
        call_ctx = get_current_chat_context()
        if call_ctx is None:
            return "当前不在对话上下文中，无法创建个人提醒。"
        try:
            row = await self.service_create(
                user_id=call_ctx.user_id,
                group_id=call_ctx.group_id,
                message_type=call_ctx.message_type,
                platform=call_ctx.platform,
                when=when,
                content=content,
            )
        except Exception as exc:
            return f"创建提醒失败：{exc}"
        return f"已设定提醒 #{row['id']}：{row['label']} — {row['content']}"

    async def _tool_reminder_list(self) -> str:
        call_ctx = get_current_chat_context()
        if call_ctx is None:
            return "当前不在对话上下文中，无法查询提醒。"
        rows = await self.service_list(user_id=call_ctx.user_id, status="pending", limit=50)
        if not rows:
            return "你目前没有待触发的提醒。"
        return "待触发提醒：\n" + "\n".join(_format_reminder_line(r) for r in rows)

    async def _tool_reminder_cancel(self, reminder_id: int) -> str:
        call_ctx = get_current_chat_context()
        if call_ctx is None:
            return "当前不在对话上下文中，无法取消提醒。"
        try:
            rid = int(reminder_id)
        except (TypeError, ValueError):
            return "提醒编号必须为整数。"
        ok = await self.service_cancel(rid, user_id=call_ctx.user_id)
        if ok:
            return f"已取消提醒 #{rid}。"
        return f"未找到属于你的待触发提醒 #{rid}。"

    # ============ 命令处理器 ============

    async def _cmd_remind(self, ctx: MatcherContext) -> str:
        if not self._is_active():
            return "定时提醒功能当前未启用。"
        raw = (ctx.args or "").strip()
        if not raw:
            return (
                "用法：\n"
                "/remind <时间> <内容>（例：/remind 10分钟后 喝水）\n"
                "/remind list 查看待触发提醒\n"
                "/remind cancel <编号> 取消提醒"
            )
        parts = raw.split()
        head = parts[0].lower()
        if head in ("list", "ls", "列表"):
            rows = await self.service_list(user_id=ctx.user_id, status="pending", limit=50)
            if not rows:
                return "暂无待触发的提醒。"
            return "你的待触发提醒：\n" + "\n".join(_format_reminder_line(r) for r in rows)
        if head in ("cancel", "del", "rm", "取消", "删除"):
            if len(parts) < 2:
                return "格式：/remind cancel <编号>"
            try:
                rid = int(parts[1].lstrip("#"))
            except ValueError:
                return "提醒编号必须是数字。"
            ok = await self.service_cancel(rid, user_id=ctx.user_id)
            return f"已取消提醒 #{rid}。" if ok else f"未找到属于你的待触发提醒 #{rid}。"

        # 解析时间 + 内容：先试首词，失败再试前两词（支持「明天 下午3点 开会」「2026-12-25 09:00 开会」）
        when_expr = ""
        content = ""
        last_err: Exception | None = None
        for split_idx in (1, 2):
            if len(parts) <= split_idx:
                continue
            cand_when = " ".join(parts[:split_idx])
            cand_content = " ".join(parts[split_idx:]).strip()
            try:
                parse_reminder_time(cand_when)
                when_expr = cand_when
                content = cand_content
                break
            except ValueError as exc:
                last_err = exc
        if not when_expr:
            return f"无法创建提醒：{last_err or '格式：/remind <时间> <内容>'}"
        try:
            row = await self.service_create(
                user_id=ctx.user_id,
                group_id=ctx.group_id,
                message_type=ctx.message_type,
                platform=ctx.platform or "",
                when=when_expr,
                content=content,
            )
        except Exception as exc:
            return f"创建提醒失败：{exc}"
        return f"已设定提醒 #{row['id']}：{row['label']} — {row['content']}"

    # ============ Web API ============

    async def _api_status(self, request: Any) -> dict[str, Any]:
        return self.get_status_summary()

    async def _api_list(self, request: Any) -> dict[str, Any]:
        status = (request.query_params.get("status") or "all").strip()
        user_id = (request.query_params.get("user_id") or "").strip() or None
        rows = await self.service_list(user_id=user_id, status=status, limit=200)
        return {**self.get_status_summary(), "items": rows}

    async def _api_add(self, request: Any) -> Any:
        try:
            body = await request.json()
        except Exception:
            return ({"detail": "请求体必须为 JSON"}, 400)
        if not isinstance(body, dict):
            return ({"detail": "请求体必须为 JSON 对象"}, 400)
        user_id = str(body.get("user_id") or "").strip()
        when = str(body.get("when") or "").strip()
        content = str(body.get("content") or "").strip()
        group_id = str(body.get("group_id") or "").strip()
        platform = str(body.get("platform") or "").strip()
        if not user_id or not when or not content:
            return ({"detail": "user_id、when、content 为必填项"}, 400)
        mtype = "group" if group_id else "private"
        try:
            row = await self.service_create(
                user_id=user_id,
                group_id=group_id,
                message_type=mtype,
                platform=platform,
                when=when,
                content=content,
            )
        except ValueError as exc:
            return ({"detail": str(exc)}, 400)
        except Exception as exc:
            return ({"detail": str(exc)}, 500)
        return row

    async def _api_cancel(self, request: Any) -> Any:
        try:
            body = await request.json()
        except Exception:
            return ({"detail": "请求体必须为 JSON"}, 400)
        try:
            rid = int((body or {}).get("id") or 0)
        except (TypeError, ValueError):
            return ({"detail": "id 必须为整数"}, 400)
        if rid <= 0:
            return ({"detail": "缺少有效 id"}, 400)
        ok = await self.service_cancel(rid)
        if not ok:
            return ({"detail": "未找到待触发的提醒"}, 404)
        return {"cancelled": True, "id": rid, "pending": self._pending_count}

    async def _api_delete(self, request: Any) -> Any:
        if self._store is None:
            return ({"detail": "提醒存储未初始化"}, 503)
        try:
            body = await request.json()
        except Exception:
            return ({"detail": "请求体必须为 JSON"}, 400)
        try:
            rid = int((body or {}).get("id") or 0)
        except (TypeError, ValueError):
            return ({"detail": "id 必须为整数"}, 400)
        if rid <= 0:
            return ({"detail": "缺少有效 id"}, 400)
        self._unschedule_job(rid)
        ok = await asyncio.to_thread(self._store.delete, rid)
        if not ok:
            return ({"detail": "提醒不存在"}, 404)
        await self._refresh_pending_count()
        return {"deleted": True, "id": rid, "pending": self._pending_count}
