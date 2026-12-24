# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置定时提醒插件（reminder）全面测试：解析器、存储、工具隔离、恢复补发与 Web API"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from bot.core.scheduler import BotScheduler
from bot.llm.tools import ChatCallContext, current_chat_context
from bot.plugin.builtin.reminder.parser import parse_reminder_time
from bot.plugin.builtin.reminder.store import ReminderStore
from bot.plugin.matcher import MatcherContext

os.environ.setdefault("QINGCI_TEST", "1")


def _base_now() -> datetime:
    # 2026-12-24 10:00:00 +08:00
    return datetime(2026, 12, 24, 10, 0, 0, tzinfo=timezone(timedelta(hours=8)))


def test_parse_reminder_time_variants():
    now = _base_now()

    s1 = parse_reminder_time("10分钟后", now=now)
    assert s1.kind == "once" and s1.run_at == now + timedelta(minutes=10)

    s2 = parse_reminder_time("1小时30分钟后", now=now)
    assert s2.kind == "once" and s2.run_at == now + timedelta(hours=1, minutes=30)

    s3 = parse_reminder_time("半小时后", now=now)
    assert s3.kind == "once" and s3.run_at == now + timedelta(minutes=30)

    s4 = parse_reminder_time("2026-12-25 09:00", now=now)
    assert s4.kind == "once" and s4.run_at == datetime(2026, 12, 25, 9, 0, tzinfo=now.tzinfo)

    s5 = parse_reminder_time("明天下午3点半", now=now)
    assert s5.kind == "once" and s5.run_at == datetime(2026, 12, 25, 15, 30, tzinfo=now.tzinfo)

    # 已过时刻自动顺延明天
    s6 = parse_reminder_time("09:00", now=now)
    assert s6.kind == "once" and s6.run_at == datetime(2026, 12, 25, 9, 0, tzinfo=now.tzinfo)

    s7 = parse_reminder_time("每天 08:30", now=now)
    assert s7.kind == "cron" and s7.cron_expr == "30 8 * * *"

    s8 = parse_reminder_time("每周五下午6点半", now=now)
    assert s8.kind == "cron" and s8.cron_expr == "30 18 * * fri"

    with pytest.raises(ValueError):
        parse_reminder_time("2020-01-01 00:00", now=now)
    with pytest.raises(ValueError):
        parse_reminder_time("随便说说", now=now)


def test_reminder_store_crud(tmp_path: Path):
    store = ReminderStore(tmp_path / "reminders.db")
    try:
        r1 = store.create(
            user_id="1001", content="喝水", kind="once", run_at="2026-12-25T10:00:00+08:00"
        )
        assert r1["status"] == "pending"
        assert store.count_pending(user_id="1001") == 1
        # 他人不能取消
        assert store.cancel(r1["id"], user_id="9999") is False
        assert store.cancel(r1["id"], user_id="1001") is True
        assert store.count_pending(user_id="1001") == 0
        assert store.delete(r1["id"]) is True
        assert store.get(r1["id"]) is None
    finally:
        store.close()


async def test_reminder_plugin_tools_isolation_commands_and_delivery(bot, tmp_path, monkeypatch):
    """覆盖 LLM 工具用户隔离、/remind 命令、群/私聊到期推送、EventBus 与启停生命周期"""
    from bot.plugin.protocol.base import PluginBase

    monkeypatch.setattr(PluginBase, "data_dir", property(lambda self: tmp_path / self.name))
    bot.scheduler = BotScheduler()
    events: list[tuple[str, dict]] = []

    async def _on_evt(evt: str, data: dict) -> None:
        events.append((evt, data))

    for topic in ("reminder.created", "reminder.triggered", "reminder.cancelled"):
        await bot.event_bus.subscribe(topic, _on_evt)

    await bot.plugin_manager.load_builtin(bot)
    plugin = bot.plugin_manager.get("reminder")
    assert plugin is not None and plugin.name == "reminder"
    assert bot.tool_registry.has("reminder_create") is True
    assert bot.tool_registry.has("reminder_list") is True
    assert bot.tool_registry.has("reminder_cancel") is True

    # 1. 用户 A 通过 LLM 工具创建群聊提醒
    ctx_a = ChatCallContext(
        session_key="group:888:101",
        user_id=101,
        group_id=888,
        message_type="group",
        platform="onebot",
    )
    tok = current_chat_context.set(ctx_a)
    try:
        res_create = await bot.tool_registry.execute(
            "reminder_create", {"when": "30分钟后", "content": "站会"}
        )
        res_list = await bot.tool_registry.execute("reminder_list", {})
    finally:
        current_chat_context.reset(tok)

    assert "站会" in res_create and "站会" in res_list
    created_id = int(res_create.split("#")[1].split("：")[0])
    assert plugin.get_status_summary()["pending"] == 1

    # 2. 用户 B 尝试越权取消用户 A 的提醒 -> 必须失败
    ctx_b = ChatCallContext(
        session_key="private:202",
        user_id=202,
        group_id=0,
        message_type="private",
        platform="onebot",
    )
    tok_b = current_chat_context.set(ctx_b)
    try:
        res_cancel_b = await bot.tool_registry.execute(
            "reminder_cancel", {"reminder_id": created_id}
        )
    finally:
        current_chat_context.reset(tok_b)
    assert "未找到" in res_cancel_b

    # 3. 触发提醒推送到群聊（带 @ 提及）
    await plugin._fire_reminder(created_id)
    assert bot.connection.sent
    mtype, target, text = bot.connection.sent[-1]
    assert mtype == "group" and target == 888 and "站会" in text
    assert plugin.get_status_summary()["pending"] == 0
    assert any(e[0] == "reminder.triggered" for e in events)

    # 4. /remind 命令创建 + 取消（私聊）
    cmd_create = MatcherContext(
        user_id=101, message_type="private", args="10分钟后 喝水", platform="onebot"
    )
    reply_add = await plugin._cmd_remind(cmd_create)
    assert "喝水" in reply_add
    rid2 = int(reply_add.split("#")[1].split("：")[0])

    cmd_cancel = MatcherContext(
        user_id=101, message_type="private", args=f"cancel {rid2}", platform="onebot"
    )
    assert "已取消" in await plugin._cmd_remind(cmd_cancel)
    assert any(e[0] == "reminder.cancelled" for e in events)

    # 5. 禁用 / 启用 / 卸载工具联动
    await bot.plugin_manager.disable("reminder")
    assert bot.tool_registry.has("reminder_create") is False
    await bot.plugin_manager.enable("reminder")
    assert bot.tool_registry.has("reminder_create") is True
    await bot.plugin_manager.unload("reminder")
    assert bot.tool_registry.has("reminder_create") is False


async def test_reminder_restore_missed_grace_and_expired(bot, tmp_path, monkeypatch):
    """重启恢复时：容忍期内一次性提醒补发，超期标记 failed"""
    from bot.plugin.protocol.base import PluginBase

    data_dir = tmp_path / "reminder"
    monkeypatch.setattr(PluginBase, "data_dir", property(lambda self: data_dir))
    store = ReminderStore(data_dir / "reminders.db")
    now = datetime.now().astimezone()
    r_grace = store.create(
        user_id="101",
        content="容忍期内补发",
        kind="once",
        run_at=(now - timedelta(minutes=5)).isoformat(),
        platform="onebot",
    )
    r_expired = store.create(
        user_id="101",
        content="过期太久不补发",
        kind="once",
        run_at=(now - timedelta(hours=5)).isoformat(),
        platform="onebot",
    )
    store.close()

    bot.scheduler = BotScheduler()
    await bot.plugin_manager.load_builtin(bot)
    await asyncio.sleep(0.05)

    plugin = bot.plugin_manager.get("reminder")
    assert plugin is not None and plugin.name == "reminder"
    assert any("离线期间到期补发" in m[2] and "容忍期内补发" in m[2] for m in bot.connection.sent)
    assert plugin._store is not None
    assert plugin._store.get(r_grace["id"])["status"] == "done"
    assert plugin._store.get(r_expired["id"])["status"] == "failed"


async def test_reminder_web_api_crud(bot, tmp_path, monkeypatch):
    """验证提醒插件 Web API 全链路"""
    from api.auth import set_config_path
    from bot.plugin.protocol.base import PluginBase

    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        yaml.safe_dump({"api_key": "", "bot": {"admin_users": []}}, allow_unicode=True),
        encoding="utf-8",
    )
    set_config_path(cfg_path)
    monkeypatch.setattr(PluginBase, "data_dir", property(lambda self: tmp_path / self.name))
    bot.scheduler = BotScheduler()
    await bot.plugin_manager.load_builtin(bot)

    from api.server import create_app

    app = create_app()
    bot.plugin_manager.set_web_app(app)

    with TestClient(app) as client:
        r_add = client.post(
            "/api/plugin-web/reminder/add",
            json={"user_id": "1001", "when": "每天 08:30", "content": "晨间简报"},
        )
        assert r_add.status_code == 200
        rid = r_add.json()["id"]

        r_list = client.get("/api/plugin-web/reminder/list", params={"status": "pending"})
        assert r_list.status_code == 200
        assert any(i["id"] == rid for i in r_list.json()["items"])

        r_status = client.get("/api/plugin-web/reminder/status")
        assert r_status.status_code == 200 and r_status.json()["pending"] == 1

        r_cancel = client.post("/api/plugin-web/reminder/cancel", json={"id": rid})
        assert r_cancel.status_code == 200 and r_cancel.json()["cancelled"] is True

        r_del = client.post("/api/plugin-web/reminder/delete", json={"id": rid})
        assert r_del.status_code == 200 and r_del.json()["deleted"] is True
