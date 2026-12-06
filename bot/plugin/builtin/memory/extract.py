# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""从用户消息里提炼值得长期记住的事实（确定性规则，不调用模型）

## 为什么先不做「让模型自己判断该记什么」

那是最容易想到的方案，但代价很实在：每轮对话多一次推理调用，贵且慢，
且模型输出不稳定——同一句话两次运行可能给出不同的记忆条目，去重、演化、
可复现测试全都变难。这里用可枚举的规则覆盖「显式记住 / 称呼与身份 /
地域 / 偏好 / 禁忌与过敏 / 宠物 / 学习与习惯 / 我的 X 是 Y」等高价值个人事实，
行为可预测、零额外成本、可单元测试。

需要更强的抽取能力时，把 ``extract_facts`` 换成模型实现即可——上层契约
（返回 :class:`Fact` 列表）不变，插件其余部分无需改动。

规则刻意保守：按子句过滤问句，宁可少记，也不要把寒暄、疑问、反问句错记成用户属性。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 单条事实的长度上限：太长的"事实"往往是整段叙述，记了也没法用
_MAX_FACT_LEN = 60
# 单条消息最多提炼几条，防止一段长文撑进十几条碎片记忆
_MAX_FACTS_PER_MESSAGE = 3

# 显式要求记住 —— 直接进永久层，不参与衰减
# 用字符串拼接而非 % / f-string：正则里的 {2,60} 在 f-string 中要写成
# {{2,60}}，可读性差且容易写漏（ruff UP031 也不允许 % 格式化）。
_EXPLICIT_MAX = "{2," + str(_MAX_FACT_LEN) + "}"
_EXPLICIT = (
    re.compile(r"(?:请|麻烦|帮我)?记住[：:，,、\s]*(?P<v>." + _EXPLICIT_MAX + r")"),
    re.compile(r"(?:帮我)?记一下[：:，,、\s]*(?P<v>." + _EXPLICIT_MAX + r")"),
    re.compile(r"别忘(?:了|记)?[：:，,、\s]*(?P<v>." + _EXPLICIT_MAX + r")"),
    re.compile(r"以后记得[：:，,、\s]*(?P<v>." + _EXPLICIT_MAX + r")"),
)

# 自称/称呼
_NAME = (
    re.compile(r"(?:以后|之后|请)?叫我(?P<v>[\u4e00-\u9fa5A-Za-z0-9_]{1,12})"),
    re.compile(r"我(?:的名字)?叫(?P<v>[\u4e00-\u9fa5A-Za-z0-9_]{1,12})"),
)

# 职业 / 身份（白名单后缀，避免把「我是真的累」「我是觉得」误判为身份）
_ROLE = (
    re.compile(
        r"我是(?:一名|一个|个)?(?P<v>[\u4e00-\u9fa5A-Za-z0-9]{0,8}"
        r"(?:程序员|开发者|工程师|设计师|学生|大学生|研究生|博士生|高中生|初中生|"
        r"老师|教师|医生|护士|律师|产品经理|运营|运维|架构师|算法|前端|后端|全栈|"
        r"测试|会计|自由职业者|创业者|主播|画师|作家|编辑|厨师))"
    ),
    re.compile(r"我是做(?P<v>[\u4e00-\u9fa5A-Za-z0-9]{2,14})的(?=$|[，。！？,.!?\s])"),
)

# 地域 / 居住地 / 来自
_LOCATION = (
    re.compile(r"我住在(?P<v>[\u4e00-\u9fa5A-Za-z]{2,12})"),
    re.compile(r"我来自(?P<v>[\u4e00-\u9fa5A-Za-z]{2,12})"),
    re.compile(r"我是(?P<v>[\u4e00-\u9fa5]{2,8})人(?=$|[，。！？,.!?\s])"),
    re.compile(r"我在(?P<v>[\u4e00-\u9fa5A-Za-z]{2,10})(?P<act>工作|生活|上班|读书|上学)"),
)

# 偏好（喜欢/讨厌）
_PREFERENCE = (
    re.compile(r"我(?:很|最|特别|超级|挺|比较)?(?:喜欢|爱|偏爱)(?P<v>[^\s，。！？,.!?]{1,20})"),
    re.compile(
        r"我(?:很|最|特别|挺|比较)?(?:不喜欢|讨厌|受不了|害怕)(?P<v>[^\s，。！？,.!?]{1,20})"
    ),
)

# 过敏 / 忌口（高价值生活事实）
_ALLERGY = re.compile(r"我对(?P<v>[^\s，。！？,.!?]{1,16})过敏")
_DIET = re.compile(r"我(?:不吃|忌口)(?P<v>[^\s，。！？,.!?]{1,16})")

# 学习 / 宠物 / 习惯
_LEARNING = re.compile(
    r"我(?:正在|在|最近在)学(?:习)?\s*(?P<v>[\u4e00-\u9fa5A-Za-z0-9+#._-]{1,20})"
)
_PET = re.compile(r"我养了(?:一只|一条|两只|几只|只|条)?(?P<v>[\u4e00-\u9fa5A-Za-z0-9]{1,12})")
_HABIT = re.compile(r"我(?:平时|经常|习惯|每天都会?)(?P<v>[^\s，。！？,.!?]{2,20})")

# 「我的 X 是 Y」
_MINE = re.compile(
    r"我的(?P<key>[\u4e00-\u9fa5A-Za-z0-9]{1,10})(?:是|叫)(?P<val>[^\s，。！？,.!?]{1,20})"
)

# 「叫我」后面跟的常常是动词而不是称呼（"叫我看看这个"）。这里用前缀黑名单
# 挡掉高频误判：宁可漏记一个昵称，也不要把动词短语写进"对方希望你称呼其为"。
_NON_NAME_PREFIXES = (
    "看看",
    "一下",
    "一声",
    "知道",
    "说",
    "做",
    "去",
    "来",
    "先",
    "别",
    "不要",
    "记住",
    "想想",
    "试试",
    "瞧瞧",
)

# 「我是XX人」里非地名的常见词，避免把「我是好人」「我是新手人」错记成籍贯
_NON_LOCATION_PEOPLE = frozenset(
    {
        "好",
        "坏",
        "大",
        "小",
        "新",
        "老",
        "普通",
        "成年",
        "年轻",
        "聪明",
        "笨",
        "懒",
        "忙",
        "穷",
        "富",
    }
)

# 句子与逗号子句分隔：保留终止标点以便逐句判断是否问句
_SENTENCE_SPLIT = re.compile(r"[^。！？!?\n；;]+[。！？!?\n；;]*")
_CLAUSE_SPLIT = re.compile(r"[，,]+")


def _plausible_name(name: str) -> bool:
    """判断 ``叫我``/``我叫`` 后面捕获的是否像称呼"""
    if not name or len(name) > 12:
        return False
    return not any(name.startswith(p) for p in _NON_NAME_PREFIXES)


# 称呼末尾的语气/填充词：「叫我阿鱼就行」里的「就行」不是名字的一部分
_NAME_TAIL = re.compile(r"(?:就行|就好|好了|吧|呀|啊|哦|啦|呢|嘛|哈|喔)+$")


def _trim_name(name: str) -> str:
    return _NAME_TAIL.sub("", name).strip()


# 疑问/反问句式不提炼：问句里的「我喜欢吗」不是事实
_QUESTION_HINTS = ("吗", "?", "？", "什么", "怎么", "为什么", "是不是")


@dataclass(frozen=True, slots=True)
class Fact:
    """一条待写入记忆的事实

    Attributes:
        content: 可直接展示、也可直接注入提示词的自然语言陈述
        importance: 初始显著性 0..1
        permanent: 是否直接进永久层（用户明确要求记住）
    """

    content: str
    importance: float
    permanent: bool = False


def _clean(text: str) -> str:
    """去掉首尾标点与空白，压掉内部连续空白"""
    return re.sub(r"\s+", " ", text).strip(" \t\r\n，。！？、；：,.!?;:")


def _looks_like_question(text: str) -> bool:
    return any(h in text for h in _QUESTION_HINTS)


def _declarative_segments(text: str) -> list[str]:
    """切分出非疑问句的陈述片段

    这样「我叫小青，今天天气怎么样？」仍能提炼出「我叫小青」，
    同时丢弃后半句的提问，不再因为末尾一个问号把整条消息全盘跳过。
    """
    segments: list[str] = []
    for sentence in _SENTENCE_SPLIT.findall(text):
        if not sentence.strip():
            continue
        if not _looks_like_question(sentence):
            segments.append(sentence)
            continue
        # 句中带问号/疑问词时，尝试按逗号拆分，只保留前半段纯陈述子句
        clauses = _CLAUSE_SPLIT.split(sentence)
        if len(clauses) > 1:
            for clause in clauses:
                if clause.strip() and not _looks_like_question(clause):
                    segments.append(clause)
    return segments


def extract_facts(text: str) -> list[Fact]:
    """从一条用户消息里提炼事实（最多 ``_MAX_FACTS_PER_MESSAGE`` 条）

    只处理用户自己说的话——助手回复里的内容可能是模型编的，不能当作事实
    沉淀（那会把幻觉固化进长期记忆，越用越错）。
    """
    if not text or len(text) > 500:
        # 超长消息多半是粘贴的文章/代码，不是自我介绍
        return []

    segments = _declarative_segments(text)
    if not segments:
        return []

    facts: list[Fact] = []
    seen: set[str] = set()

    def _add(content: str, importance: float, permanent: bool = False) -> None:
        content = _clean(content)
        if not content or content in seen:
            return
        seen.add(content)
        facts.append(Fact(content=content, importance=importance, permanent=permanent))

    for seg in segments:
        # 1) 显式要求记住：优先级最高，内容原样保留
        explicit_hit = False
        for pattern in _EXPLICIT:
            for m in pattern.finditer(seg):
                _add(m.group("v"), 1.0, permanent=True)
                explicit_hit = True
        if explicit_hit:
            # 显式指令已整段记录，避免同一子句被下面规则再拆出重复片段
            continue

        # 2) 称呼 / 名字
        for pattern in _NAME:
            for m in pattern.finditer(seg):
                name = _trim_name(_clean(m.group("v")))
                if _plausible_name(name):
                    _add(f"对方希望你称呼其为「{name}」", 0.8)

        # 3) 过敏 / 忌口
        for m in _ALLERGY.finditer(seg):
            val = _clean(m.group("v"))
            if val:
                _add(f"对方对「{val}」过敏", 0.85)
        for m in _DIET.finditer(seg):
            val = _clean(m.group("v"))
            if val:
                _add(f"对方不吃「{val}」", 0.75)

        # 4) 职业 / 身份
        for idx, pattern in enumerate(_ROLE):
            for m in pattern.finditer(seg):
                role = _clean(m.group("v"))
                if role:
                    label = f"对方是做「{role}」的" if idx == 1 else f"对方的身份是「{role}」"
                    _add(label, 0.7)

        # 5) 地域 / 居住地
        for idx, pattern in enumerate(_LOCATION):
            for m in pattern.finditer(seg):
                loc = _clean(m.group("v"))
                if not loc:
                    continue
                if idx == 2 and loc in _NON_LOCATION_PEOPLE:
                    continue
                if idx == 0:
                    _add(f"对方住在「{loc}」", 0.65)
                elif idx == 1:
                    _add(f"对方来自「{loc}」", 0.65)
                elif idx == 2:
                    _add(f"对方是「{loc}」人", 0.65)
                else:
                    act = m.group("act")
                    _add(f"对方在「{loc}」{act}", 0.65)

        # 6) 偏好
        for idx, pattern in enumerate(_PREFERENCE):
            for m in pattern.finditer(seg):
                verb = "不喜欢" if idx == 1 else "喜欢"
                _add(f"对方{verb}「{_clean(m.group('v'))}」", 0.6)

        # 7) 学习 / 宠物 / 习惯
        for m in _LEARNING.finditer(seg):
            val = _clean(m.group("v"))
            if val:
                _add(f"对方在学习「{val}」", 0.6)
        for m in _PET.finditer(seg):
            val = _clean(m.group("v"))
            if val:
                _add(f"对方养了「{val}」", 0.65)
        for m in _HABIT.finditer(seg):
            val = _clean(m.group("v"))
            if val:
                _add(f"对方平时习惯「{val}」", 0.55)

        # 8) 我的 X 是 Y
        for m in _MINE.finditer(seg):
            key, val = _clean(m.group("key")), _clean(m.group("val"))
            if key and val:
                _add(f"对方的{key}是「{val}」", 0.65)

    return facts[:_MAX_FACTS_PER_MESSAGE]


__all__ = ["Fact", "extract_facts"]
