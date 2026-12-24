# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""定时提醒 SQLite 存储（WAL 模式，线程安全，兼容数字 ID 与非数字 OpenID）"""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


class ReminderStore:
    """定时提醒持久化存储"""

    def __init__(self, db_path: Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL DEFAULT '',
                    message_type TEXT NOT NULL DEFAULT 'private',
                    platform TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    run_at TEXT NOT NULL DEFAULT '',
                    cron_expr TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    triggered_at TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT ''
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_reminders_status ON reminders(status)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_reminders_user ON reminders(user_id, status)"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create(
        self,
        *,
        user_id: int | str,
        group_id: int | str = "",
        message_type: str = "private",
        platform: str = "",
        content: str,
        kind: str,
        run_at: str = "",
        cron_expr: str = "",
    ) -> dict[str, Any]:
        uid = str(user_id or "").strip()
        gid = "" if group_id in (None, "", 0, "0") else str(group_id).strip()
        mtype = "group" if message_type == "group" and gid else "private"
        now_iso = _utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO reminders (
                    user_id, group_id, message_type, platform, content,
                    kind, run_at, cron_expr, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    uid,
                    gid,
                    mtype,
                    str(platform or ""),
                    content.strip(),
                    kind,
                    run_at,
                    cron_expr,
                    now_iso,
                ),
            )
            self._conn.commit()
            rid = int(cur.lastrowid or 0)
            row = self._conn.execute("SELECT * FROM reminders WHERE id = ?", (rid,)).fetchone()
        assert row is not None
        return _row_to_dict(row)

    def get(self, reminder_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reminders WHERE id = ?", (int(reminder_id),)
            ).fetchone()
        return _row_to_dict(row) if row is not None else None

    def list_reminders(
        self,
        *,
        user_id: int | str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if user_id is not None and str(user_id).strip() != "":
            clauses.append("user_id = ?")
            params.append(str(user_id).strip())
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        lim = max(1, min(500, int(limit)))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM reminders {where} ORDER BY id DESC LIMIT ?",
                (*params, lim),
            ).fetchall()
        return [_row_to_dict(r) for r in rows]

    def count_pending(self, *, user_id: int | str | None = None) -> int:
        with self._lock:
            if user_id is not None and str(user_id).strip() != "":
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM reminders WHERE status = 'pending' AND user_id = ?",
                    (str(user_id).strip(),),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM reminders WHERE status = 'pending'"
                ).fetchone()
        return int(row[0] or 0) if row is not None else 0

    def cancel(self, reminder_id: int, *, user_id: int | str | None = None) -> bool:
        with self._lock:
            if user_id is not None and str(user_id).strip() != "":
                cur = self._conn.execute(
                    """
                    UPDATE reminders
                    SET status = 'cancelled'
                    WHERE id = ? AND user_id = ? AND status = 'pending'
                    """,
                    (int(reminder_id), str(user_id).strip()),
                )
            else:
                cur = self._conn.execute(
                    "UPDATE reminders SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
                    (int(reminder_id),),
                )
            self._conn.commit()
            return cur.rowcount > 0

    def delete(self, reminder_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM reminders WHERE id = ?", (int(reminder_id),))
            self._conn.commit()
            return cur.rowcount > 0

    def mark_triggered(self, reminder_id: int, *, done: bool, error: str = "") -> None:
        now_iso = _utc_now_iso()
        new_status = "done" if done else "pending"
        with self._lock:
            if error and done:
                self._conn.execute(
                    """
                    UPDATE reminders
                    SET status = 'failed', triggered_at = ?, last_error = ?
                    WHERE id = ?
                    """,
                    (now_iso, error[:300], int(reminder_id)),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE reminders
                    SET status = ?, triggered_at = ?, last_error = ?
                    WHERE id = ?
                    """,
                    (new_status, now_iso, error[:300], int(reminder_id)),
                )
            self._conn.commit()
