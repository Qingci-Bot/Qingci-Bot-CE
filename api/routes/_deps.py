# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""API 路由层共享 Bot 实例获取辅助函数"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException

from bot.core.bot import get_bot as _get_bot

_DEFAULT_UNAVAILABLE_DETAIL = "Bot 未初始化，请先启动 Bot 服务"


def get_bot_or_none(getter: Callable[[], Any] | None = None) -> Any | None:
    """安全获取当前 Bot 实例；未初始化时返回 ``None``。"""
    try:
        return (getter or _get_bot)()
    except RuntimeError:
        return None


def require_bot(
    *,
    detail: str = _DEFAULT_UNAVAILABLE_DETAIL,
    require_db: bool = False,
    getter: Callable[[], Any] | None = None,
) -> Any:
    """获取当前 Bot 实例；未初始化（或要求 DB 且 DB 未就绪）时抛出 503。"""
    bot = get_bot_or_none(getter)
    if bot is None or (require_db and getattr(bot, "db", None) is None):
        raise HTTPException(status_code=503, detail=detail)
    return bot
