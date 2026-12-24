# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""提醒时间表达式解析器（纯 Python，零外部依赖）

支持表达式：
- 相对时间：``30秒后``、``10分钟后``、``2小时后``、``1小时30分钟后``、``3天后``、``半小时后``
- 日期时刻：``2026-12-25 09:00``、``明天 下午3点半``、``后天 18:30``、``今天 22:00``
- 裸时刻：``09:00``、``21:30``、``下午5点``（若今天已过则顺延到明天）
- 周期提醒：``每天 08:30``、``每天早上8点``、``每周一 09:00``、``每周五下午6点半``
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

_CN_DIGITS: dict[str, int] = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

_WEEKDAY_MAP: dict[str, str] = {
    "一": "mon",
    "二": "tue",
    "三": "wed",
    "四": "thu",
    "五": "fri",
    "六": "sat",
    "日": "sun",
    "天": "sun",
}

_WEEKDAY_LABEL: dict[str, str] = {
    "mon": "周一",
    "tue": "周二",
    "wed": "周三",
    "thu": "周四",
    "fri": "周五",
    "sat": "周六",
    "sun": "周日",
}

_RELATIVE_RE = re.compile(
    r"^(?:(?P<days>\d+)\s*天)?"
    r"(?:(?P<hours>\d+)\s*(?:小时|时|h))?"
    r"(?:(?P<minutes>\d+)\s*(?:分钟|分|m))?"
    r"(?:(?P<seconds>\d+)\s*(?:秒钟|秒|s))?"
    r"\s*之?后$",
    re.IGNORECASE,
)

_ABS_DT_RE = re.compile(
    r"^(?P<y>\d{4})[-/](?P<mo>\d{1,2})[-/](?P<d>\d{1,2})\s+"
    r"(?P<h>\d{1,2})[:：](?P<mi>\d{2})(?:[:：](?P<s>\d{2}))?$"
)

_DAY_TIME_RE = re.compile(
    r"^(?P<day>今天|明天|后天)\s*(?P<period>凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*(?P<clock>.+)$"
)

_DAILY_RE = re.compile(r"^每天\s*(?P<period>凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*(?P<clock>.+)$")

_WEEKLY_RE = re.compile(
    r"^每(?:周|星期)(?P<dow>[一二三四五六日天])\s*"
    r"(?P<period>凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*(?P<clock>.+)$"
)

_CLOCK_COLON_RE = re.compile(r"^(?P<h>\d{1,2})[:：](?P<mi>\d{2})$")
_CLOCK_CN_RE = re.compile(
    r"^(?P<h>[0-9零一二两三四五六七八九十]{1,3})\s*(?:点|时)\s*"
    r"(?:(?P<half>半)|(?P<mi>[0-9零一二三四五六七八九十]{1,3})\s*分?)?$"
)

_USAGE_HINT = (
    "支持格式：10分钟后、1小时30分钟后、2026-12-25 09:00、"
    "明天下午3点半、09:30、每天 08:30、每周一 09:00"
)


@dataclass(frozen=True, slots=True)
class ParsedSchedule:
    """解析后的提醒调度计划"""

    kind: Literal["once", "cron"]
    run_at: datetime | None
    cron_expr: str
    label: str


def _parse_cn_number(raw: str) -> int | None:
    text = raw.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        parts = text.split("十", 1)
        tens = 1 if not parts[0] else _CN_DIGITS.get(parts[0])
        ones = 0 if not parts[1] else _CN_DIGITS.get(parts[1])
        if tens is None or ones is None:
            return None
        return tens * 10 + ones
    if len(text) == 1 and text in _CN_DIGITS:
        return _CN_DIGITS[text]
    return None


def _apply_period(hour: int, period: str | None) -> int:
    if not period:
        return hour
    if period in ("下午", "傍晚", "晚上") and 1 <= hour <= 11:
        return hour + 12
    if period == "中午" and 1 <= hour <= 4:
        return hour + 12
    if period == "凌晨" and hour == 12:
        return 0
    return hour


def _parse_clock(raw: str, period: str | None = None) -> tuple[int, int] | None:
    text = raw.strip()
    m = _CLOCK_COLON_RE.fullmatch(text)
    if m:
        hour = _apply_period(int(m.group("h")), period)
        minute = int(m.group("mi"))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
        return None
    m = _CLOCK_CN_RE.fullmatch(text)
    if m:
        h_val = _parse_cn_number(m.group("h"))
        if h_val is None:
            return None
        hour = _apply_period(h_val, period)
        if m.group("half"):
            minute = 30
        elif m.group("mi"):
            mi_val = _parse_cn_number(m.group("mi"))
            if mi_val is None:
                return None
            minute = mi_val
        else:
            minute = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
        return None
    return None


def _local_now() -> datetime:
    return datetime.now().astimezone()


def parse_reminder_time(expr: str, *, now: datetime | None = None) -> ParsedSchedule:
    """将中文/常用时间表达式解析为一次性时间或 5 字段 cron 表达式"""
    text = (expr or "").strip()
    if not text:
        raise ValueError(f"时间不能为空。{_USAGE_HINT}")

    base = now if now is not None else _local_now()
    if base.tzinfo is None:
        base = base.astimezone()

    # 1. 常见中文相对口语
    if text in ("半小时后", "半小时之后"):
        target = base + timedelta(minutes=30)
        return ParsedSchedule("once", target, "", target.strftime("%Y-%m-%d %H:%M:%S"))
    if text in ("一刻钟后", "一刻钟之后"):
        target = base + timedelta(minutes=15)
        return ParsedSchedule("once", target, "", target.strftime("%Y-%m-%d %H:%M:%S"))

    # 2. 相对时间：10分钟后 / 1小时30分钟后 / 3天后 / 30秒后
    m = _RELATIVE_RE.fullmatch(text)
    if m and any(m.group(k) for k in ("days", "hours", "minutes", "seconds")):
        delta = timedelta(
            days=int(m.group("days") or 0),
            hours=int(m.group("hours") or 0),
            minutes=int(m.group("minutes") or 0),
            seconds=int(m.group("seconds") or 0),
        )
        if delta.total_seconds() <= 0:
            raise ValueError(f"相对时间必须大于 0。{_USAGE_HINT}")
        target = base + delta
        return ParsedSchedule("once", target, "", target.strftime("%Y-%m-%d %H:%M:%S"))

    # 3. 周期：每天 HH:MM / 每天早上8点
    m = _DAILY_RE.fullmatch(text)
    if m:
        clock = _parse_clock(m.group("clock"), m.group("period"))
        if clock is None:
            raise ValueError(f"无法识别时间「{text}」。{_USAGE_HINT}")
        hour, minute = clock
        cron_expr = f"{minute} {hour} * * *"
        return ParsedSchedule("cron", None, cron_expr, f"每天 {hour:02d}:{minute:02d}")

    # 4. 周期：每周一 HH:MM / 每星期五下午6点半
    m = _WEEKLY_RE.fullmatch(text)
    if m:
        dow = _WEEKDAY_MAP[m.group("dow")]
        clock = _parse_clock(m.group("clock"), m.group("period"))
        if clock is None:
            raise ValueError(f"无法识别时间「{text}」。{_USAGE_HINT}")
        hour, minute = clock
        cron_expr = f"{minute} {hour} * * {dow}"
        return ParsedSchedule(
            "cron", None, cron_expr, f"每{_WEEKDAY_LABEL[dow]} {hour:02d}:{minute:02d}"
        )

    # 5. 绝对日期时间：YYYY-MM-DD HH:MM[:SS]
    m = _ABS_DT_RE.fullmatch(text)
    if m:
        try:
            target = datetime(
                int(m.group("y")),
                int(m.group("mo")),
                int(m.group("d")),
                int(m.group("h")),
                int(m.group("mi")),
                int(m.group("s") or 0),
                tzinfo=base.tzinfo,
            )
        except ValueError:
            raise ValueError(f"日期时间无效「{text}」。{_USAGE_HINT}") from None
        if target <= base:
            raise ValueError("提醒时间必须晚于当前时间")
        return ParsedSchedule("once", target, "", target.strftime("%Y-%m-%d %H:%M:%S"))

    # 6. 今天/明天/后天 + 时刻
    m = _DAY_TIME_RE.fullmatch(text)
    if m:
        offset_days = {"今天": 0, "明天": 1, "后天": 2}[m.group("day")]
        clock = _parse_clock(m.group("clock"), m.group("period"))
        if clock is None:
            raise ValueError(f"无法识别时间「{text}」。{_USAGE_HINT}")
        hour, minute = clock
        target = (base + timedelta(days=offset_days)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if target <= base:
            raise ValueError("提醒时间必须晚于当前时间")
        return ParsedSchedule("once", target, "", target.strftime("%Y-%m-%d %H:%M:%S"))

    # 7. 裸时刻：[时段] HH:MM / H点[半]（若今天已过则自动顺延明天）
    bare_period_match = re.fullmatch(
        r"(?P<period>凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*(?P<clock>.+)", text
    )
    if bare_period_match:
        clock = _parse_clock(bare_period_match.group("clock"), bare_period_match.group("period"))
        if clock is not None:
            hour, minute = clock
            target = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= base:
                target += timedelta(days=1)
            return ParsedSchedule("once", target, "", target.strftime("%Y-%m-%d %H:%M:%S"))

    raise ValueError(f"无法识别时间「{text}」。{_USAGE_HINT}")
