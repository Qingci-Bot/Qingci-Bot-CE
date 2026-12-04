# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""内置帮助插件 - 列出当前用户可用的命令（渲染成图片，带文本兜底）

遍历 PluginManager 注册的所有 Matcher，按插件分组汇聚 /help 输出。
从 Matcher 的 meta 元信息（meta["command"] / meta["description"] /
meta["aliases"] / meta["hidden_in_help"]）读取命令信息，并逐个用
matcher.permission 过滤出当前用户可见的命令后格式化输出。

输出策略（help 长文本问题最终方案 F，见《help插件长文本问题评估报告》）：
- 首选：HTML → PNG 图片（依赖 bot.html_renderer）。图片不受 QQ/TG
  单条消息字数硬上限（2000/4096）约束，命令再多也不被"腰斩"；
  按插件拆图，单图高度超过预算时拆成多张。
- 兜底：纯文本（渲染能力不可用/渲染失败时）。行数超过阈值时折叠为
  仅命令名（方案 C），保证不开天窗。
- /help <插件名|分类|命令>：按目标筛选（方案 A），既是缩小图片内容，
  也提供可复制的文字详情，弥补"图片内命令名不可复制"的短板。

注意（P3 澄清）：help 自身 priority=1（高优先级），若其他插件注册同名
命令（如自定义 /help），本插件会优先响应——需要自定义 help 的插件请改用
更高 priority 或另起命令名。
"""

import asyncio
import hashlib
import logging
import time
from html import escape
from pathlib import Path
from typing import Any

from ...base import PluginBase
from ...matcher import MatcherContext, on_command, on_message
from ...rule import Rule

logger = logging.getLogger("qingci-bot.plugin.help")

# 命令前缀：与 SDK 的 rule.command 保持一致（固定识别 "/"，且允许省略前缀）
_COMMAND_PREFIX = "/"


def _unhandled_command_rule() -> Rule:
    """匹配「命令样式」的消息：以 / 开头且后面有实际内容

    单独的 "/" 不算命令（可能是用户手滑），不触发兜底提示。
    """

    def _check(bot, event, ctx) -> bool:
        text = ctx.plain_text or ""
        if not text.startswith(_COMMAND_PREFIX):
            return False
        return bool(text[len(_COMMAND_PREFIX) :].strip())

    return Rule(_check)


# 渲染图片宽度 / 单图最大高度（双列网格布局，超出按页拆图，配合 full_page=True 杜绝底部截断）
_IMAGE_WIDTH = 1040
_SINGLE_COL_WIDTH = 720
_IMAGE_MAX_HEIGHT = 1600
_IMAGE_SCALE = 2.0
# 文本兜底：估算行数超过该阈值时折叠为仅命令名（不带描述/别名）
_TEXT_FOLD_LIMIT = 40
# 渲染临时文件延迟清理秒数（消息发送完成后清理，防磁盘残留）
_TMP_RETENTION = 300
# 渲染图片短缓存 TTL（秒，远小于 _TMP_RETENTION 确保缓存期内文件未被清理）与条目上限
_CACHE_TTL = 60.0
_CACHE_MAX_ENTRIES = 16
# 渲染单次超时秒数
_RENDER_TIMEOUT = 30.0
# 高度估算余量（仅用于分页分批，最终实际高度由渲染器 full_page 自适应）
_ROW_HEIGHT = 44
_SUB_ROW_HEIGHT = 26
_GROUP_HEADER = 68
_GROUP_FOOTER = 28
_PAGE_CHROME_HEIGHT = 160

# 分类徽章配色（对齐 Web UI 深海星空暗色主题）
_CATEGORY_STYLES: dict[str, tuple[str, str, str]] = {
    "管理": ("rgba(251, 191, 36, 0.14)", "#fbbf24", "rgba(251, 191, 36, 0.32)"),
    "对话": ("rgba(56, 189, 248, 0.14)", "#38bdf8", "rgba(56, 189, 248, 0.32)"),
    "记忆": ("rgba(192, 132, 252, 0.14)", "#c084fc", "rgba(192, 132, 252, 0.32)"),
    "工具": ("rgba(52, 211, 153, 0.14)", "#34d399", "rgba(52, 211, 153, 0.32)"),
}
_DEFAULT_CATEGORY_STYLE = ("rgba(148, 163, 184, 0.14)", "#cbd5e1", "rgba(148, 163, 184, 0.28)")


class HelpPlugin(PluginBase):
    """帮助命令插件（Matcher 新式 API）"""

    name = "help"
    version = "1.0.0"
    author = "Qingci-Bot CE"
    description = "显示可用命令列表"
    category = "工具"

    def __init__(self) -> None:
        super().__init__()
        # 快照哈希 → (过期单调时间戳, [图片路径, ...])；多人群聊连续查 /help 避免重复渲染
        self._image_cache: dict[str, tuple[float, list[str]]] = {}

    async def on_load(self):
        logger.info("帮助插件已加载")
        self.matchers.append(
            on_command(
                ("help", "帮助"),
                description="显示可用命令",
                priority=1,
            )(self._cmd_help)
        )
        # 命令兜底：以 "/" 开头的消息若最终没有任何命令 Matcher 处理它
        # （命令未注册，或因权限不足被跳过），在这里给出明确答复。
        #
        # 为什么必须有：这类消息原本会落到聊天 Matcher（priority=50），被 LLM
        # 当普通文本回答——用户发 /status 收到一段「一切正常」的臆测，还以为
        # 命令生效了。priority=45 高于聊天、低于所有命令（1），保证只在
        # 命令体系确实无人接手时才触发。
        self.matchers.append(
            on_message(
                rule=_unhandled_command_rule(),
                priority=45,
                block=True,
                description="命令兜底提示",
            )(self._handle_unhandled_command)
        )

    async def _handle_unhandled_command(self, ctx: MatcherContext) -> str | None:
        """命令样式的消息没被任何命令 Matcher 接住时的提示

        两种情形分开说，因为用户的下一步动作完全不同：
        - 命令不存在 → 让用户去 /help 找可用命令
        - 命令存在但没权限 → 把**当前平台身份**打出来（非 OneBot 平台是
          openid 而不是 QQ 号，管理员极易填错 admin_users，表现就是
          「命令突然只剩三条」）
        """
        text = ctx.plain_text or ""
        # 去掉前缀后可能为空（用户只发了 "/"），此时 split 会返回空列表，
        # 不能直接取 [0]——那就是一个 IndexError
        parts = text[len(_COMMAND_PREFIX) :].split(maxsplit=1)
        token = parts[0].strip() if parts else ""
        if not token:
            return None
        matchers = self._find_command_matchers(token)
        if not matchers:
            return f"未找到命令 /{token}。回复 /help 查看可用命令。"
        # 有权限却仍落到这里，说明该命令主动不回复（例如参数不足时静默）。
        # 这时不该再插一句「没有权限」——那会误导。
        event = ctx.raw_event or {}
        for m in matchers:
            try:
                if await m.permission.check(self.bot, event, ctx):
                    return None
            except Exception:
                logger.warning(f"命令兜底权限检查异常: /{token}", exc_info=True)
        return (
            f"没有权限执行 /{token}。\n"
            "发 /whoami 查看自己的身份识别码，再由管理员加入配置 "
            "bot.admin_users（或 bot.super_admin）。"
        )

    def _find_command_matchers(self, token: str) -> list:
        """按命令名/别名找出所有候选 Matcher（子指令按首个词归到父命令）"""
        if self.bot is None:
            return []
        found = []
        for matcher in self.bot.plugin_manager.all_matchers():
            meta = matcher.meta or {}
            cmd = str(meta.get("command") or "")
            if not cmd:
                continue
            # 子指令的 meta["command"] 形如 "memory list"，按首词归属
            head = cmd.split(maxsplit=1)[0]
            aliases = [str(a).split(maxsplit=1)[0] for a in (meta.get("aliases") or [])]
            if token == head or token in aliases:
                found.append(matcher)
        return found

    async def on_unload(self):
        self._image_cache.clear()
        logger.info("帮助插件已卸载")

    async def _cmd_help(self, ctx: MatcherContext) -> str | list[dict]:
        """列出当前用户有权限使用的命令，按插件分组；`/help <插件|分类|命令>` 筛选"""
        assert self.bot is not None  # 运行时由 on_bot_connect 注入，仅类型收缩
        target = (ctx.args or "").strip().lower()
        plugin_commands, hidden = await self._collect_with_hidden(ctx, target)

        if plugin_commands is None:
            hint = f"与「{target}」相关的" if target else ""
            return f"未找到{hint}命令。回复 /help 查看全部。"

        image = await self._try_render_help_image(plugin_commands)
        if image is not None:
            # 图片里放不下「还有几条你没权限」，用追加文本段补一句
            extra = self._hidden_hint(ctx, hidden=hidden)
            return [*image, extra] if extra else image

        text = self._build_help_text(plugin_commands)
        hint = self._hidden_hint_text(ctx, hidden=hidden)
        return f"{text}\n\n{hint}" if hint else text

    def _hidden_hint_text(self, ctx: MatcherContext, *, hidden: int | None = None) -> str:
        """被权限过滤掉的命令提示文案（无隐藏命令时返回空串）

        只列可见命令时用户会以为「命令就这么几条」。这里只说明「还有多少条」
        以及去哪里查身份——身份识别码本身已由 /whoami 承担，帮助信息不该兼任
        身份查询（用户按 /help 找授权方式，等于在帮助里找自己的 ID）。
        """
        count = getattr(self, "_hidden_by_permission", 0) if hidden is None else hidden
        if count <= 0:
            return ""
        return (
            f"另有 {count} 条命令需要更高权限，未列出。\n"
            "发 /whoami 查看自己的身份识别码与当前权限等级。"
        )

    def _hidden_hint(self, ctx: MatcherContext, *, hidden: int | None = None) -> dict | None:
        """同 :meth:`_hidden_hint_text`，但包装成消息段（供图片路径追加）"""
        text = self._hidden_hint_text(ctx, hidden=hidden)
        return {"type": "text", "data": {"text": text}} if text else None

    # ---- 收集 ----

    async def _collect(self, ctx: MatcherContext, target: str) -> dict[str, dict] | None:
        """收集当前用户可见命令（兼容签名，仅返回命令映射）"""
        plugin_commands, _ = await self._collect_with_hidden(ctx, target)
        return plugin_commands

    async def _collect_with_hidden(
        self, ctx: MatcherContext, target: str
    ) -> tuple[dict[str, dict] | None, int]:
        """收集当前用户可见命令（含 hidden_in_help 过滤与 target 筛选）

        返回 ``(插件名 → {category, description, commands}, 权限过滤数)``；
        无可见命令/无命中时首项返回 None。
        """
        assert self.bot is not None
        event = ctx.raw_event or {}
        plugin_commands: dict[str, dict] = {}
        seen: set[str] = set()
        # 使用局部计数避免并发 /help 互相覆盖实例属性；末尾同步回实例属性兼容旧单测
        hidden_by_permission = 0

        for matcher in self.bot.plugin_manager.all_matchers():
            meta = matcher.meta or {}
            cmd = meta.get("command")
            if not cmd or cmd in seen:
                continue
            if meta.get("hidden_in_help"):
                # 内部/调试命令（on_command hidden_in_help=True）不进帮助列表
                continue
            # 权限过滤
            try:
                visible = await matcher.permission.check(self.bot, event, ctx)
            except Exception:
                logger.warning(f"帮助权限检查异常: command={cmd}", exc_info=True)
                visible = False
            if not visible:
                hidden_by_permission += 1
                continue
            seen.add(cmd)

            plugin = self.bot.plugin_manager.get(matcher.owner or "__unknown__")
            plugin_name = plugin.name if plugin else (matcher.owner or "未分类")
            plugin_category = getattr(plugin, "category", "") if plugin else ""
            plugin_desc = getattr(plugin, "description", "") if plugin else ""
            # 筛选：按目标（插件名 / 分类 / 命令名）匹配
            if target and target not in (
                plugin_name.lower(),
                plugin_category.lower(),
                cmd.lower(),
            ):
                continue

            if plugin_name not in plugin_commands:
                plugin_commands[plugin_name] = {
                    "category": plugin_category,
                    "description": plugin_desc,
                    "commands": [],
                }
            desc = meta.get("description") or ""
            aliases = [str(a) for a in (meta.get("aliases") or [])]
            # 子命令说明：由插件在 meta["subcommand_help"] 里声明。
            # 只写「/memory list|add|pin|...」这种一行说明，用户看不出每个子命令
            # 干什么——这正是「/help 显示的命令不全」的观感来源。
            subs = self._normalize_subcommands(meta.get("subcommand_help"))
            plugin_commands[plugin_name]["commands"].append((cmd, aliases, desc, subs))

        self._hidden_by_permission = hidden_by_permission
        return (plugin_commands or None), hidden_by_permission

    @staticmethod
    def _normalize_subcommands(raw: Any) -> list[tuple[str, str]]:
        """把插件声明的子命令说明归一化成 [(name, desc)]

        允许两种写法：``{"list": "列出记忆"}`` 或 ``[("list", "列出记忆")]``。
        容错：类型不对就当没声明，绝不让一条畸形元数据把整个 /help 打挂。
        """
        if isinstance(raw, dict):
            return [(str(k), str(v)) for k, v in raw.items()]
        if isinstance(raw, (list, tuple)):
            out: list[tuple[str, str]] = []
            for item in raw:
                if isinstance(item, (list, tuple)) and len(item) >= 1:
                    out.append((str(item[0]), str(item[1]) if len(item) > 1 else ""))
                elif isinstance(item, str):
                    out.append((item, ""))
            return out
        return []

    @staticmethod
    def _sorted_plugins(plugin_commands: dict[str, dict]) -> list[tuple[str, dict]]:
        """按分类（未分类垫底）与插件名排序"""
        return sorted(
            plugin_commands.items(),
            key=lambda item: (item[1]["category"] or "zzz", item[0]),
        )

    # ---- 渲染成图片（方案 F） ----

    async def _try_render_help_image(self, plugin_commands: dict[str, dict]) -> list[dict] | None:
        """尝试把命令列表渲染为高清 PNG 图片；能力不可用/失败返回 None（上层回退文本）

        采用双列均衡卡片网格 + 分页预算 + ``full_page=True`` 真实高度自适应：
        既避免单列竖图过长被 QQ/Telegram 压缩，也彻底杜绝估算高度偏小导致的底部截断。
        """
        renderer = getattr(self.bot, "html_renderer", None) if self.bot else None
        if renderer is None or not getattr(renderer, "is_supported", lambda: False)():
            return None
        sorted_plugins = self._sorted_plugins(plugin_commands)
        chunks = self._chunk_plugins(sorted_plugins)
        total_pages = len(chunks)
        total_plugins = len(sorted_plugins)
        total_commands = sum(len(info["commands"]) for _, info in sorted_plugins)

        rendered_inputs: list[tuple[str, int, int]] = []
        for idx, chunk in enumerate(chunks, 1):
            width = _SINGLE_COL_WIDTH if len(chunk) == 1 else _IMAGE_WIDTH
            html = self._build_help_html(
                chunk,
                page=idx,
                total_pages=total_pages,
                total_plugins=total_plugins,
                total_commands=total_commands,
            )
            height = self._estimate_chunk_height(chunk)
            rendered_inputs.append((html, width, height))

        cache_key = self._hash_render_inputs(rendered_inputs)
        now = time.monotonic()
        cached = self._image_cache.get(cache_key)
        if cached is not None:
            expires_at, paths = cached
            if now < expires_at and paths and all(Path(p).is_file() for p in paths):
                return [{"type": "image", "data": {"file": p}} for p in paths]
            self._image_cache.pop(cache_key, None)

        segments: list[dict] = []
        rendered_paths: list[str] = []
        try:
            for html, width, height in rendered_inputs:
                path = await renderer.render_html(
                    html,
                    width=width,
                    height=height,
                    image_format="png",
                    device_scale_factor=_IMAGE_SCALE,
                    timeout=_RENDER_TIMEOUT,
                    full_page=True,
                )
                path_str = str(path)
                rendered_paths.append(path_str)
                segments.append({"type": "image", "data": {"file": path_str}})
                self._schedule_cleanup(path)
        except Exception:
            logger.debug("帮助命令渲染失败，回退文本", exc_info=True)
            return None
        if rendered_paths:
            if len(self._image_cache) >= _CACHE_MAX_ENTRIES:
                self._image_cache.pop(next(iter(self._image_cache)))
            self._image_cache[cache_key] = (now + _CACHE_TTL, rendered_paths)
        return segments or None

    @staticmethod
    def _hash_render_inputs(rendered_inputs: list[tuple[str, int, int]]) -> str:
        """按每张图的 HTML 与尺寸生成内容指纹（命令/权限/插件变化自动失效）"""
        h = hashlib.sha256()
        for html, width, height in rendered_inputs:
            h.update(f"{width}x{height}".encode("ascii"))
            h.update(b"\x00")
            h.update(html.encode("utf-8"))
            h.update(b"\x01")
        return h.hexdigest()

    @classmethod
    def _chunk_plugins(cls, sorted_plugins: list[tuple[str, dict]]) -> list[list[tuple[str, dict]]]:
        """按双列高度预算分页；单插件超预算时内部拆分为多份（同插件名）"""
        # 双列布局每页可容纳两列各 (_IMAGE_MAX_HEIGHT - _PAGE_CHROME_HEIGHT) 的高度
        col_budget = max(400, _IMAGE_MAX_HEIGHT - _PAGE_CHROME_HEIGHT)
        chunks: list[list[tuple[str, dict]]] = []
        current: list[tuple[str, dict]] = []
        col_heights = [0, 0]

        def _add(group: tuple[str, dict]) -> None:
            nonlocal current, col_heights
            h = cls._estimate_group_height(group)
            # 放入较矮的一列，若该列放不下则开新页
            shorter = 0 if col_heights[0] <= col_heights[1] else 1
            if current and col_heights[shorter] + h > col_budget:
                chunks.append(current)
                current = []
                col_heights = [0, 0]
                shorter = 0
            current.append(group)
            col_heights[shorter] += h

        for group in sorted_plugins:
            if cls._estimate_group_height(group) > col_budget:
                for piece in cls._split_oversize_group(group, col_budget):
                    _add(piece)
                continue
            _add(group)
        if current:
            chunks.append(current)
        return chunks

    @staticmethod
    def _split_oversize_group(
        group: tuple[str, dict], budget: int = _IMAGE_MAX_HEIGHT
    ) -> list[tuple[str, dict]]:
        """单插件命令过多时拆分：每份预算内，复用同一插件名"""
        name, info = group
        rows = info["commands"]
        per = max(1, (budget - _GROUP_HEADER - _GROUP_FOOTER) // _ROW_HEIGHT)
        pieces: list[tuple[str, dict]] = []
        for i in range(0, len(rows), per):
            sub = dict(info)
            sub["commands"] = rows[i : i + per]
            pieces.append((name, sub))
        return pieces

    @staticmethod
    def _estimate_group_height(group: tuple[str, dict]) -> int:
        """单插件组估算高度：标题 + 每行命令 + 子命令 + 底部留白"""
        rows = len(group[1]["commands"])
        subs = sum(len(cmd[3]) for cmd in group[1]["commands"] if len(cmd) > 3)
        return _GROUP_HEADER + rows * _ROW_HEIGHT + subs * _SUB_ROW_HEIGHT + _GROUP_FOOTER

    @staticmethod
    def _estimate_chunk_height(chunk: list[tuple[str, dict]]) -> int:
        if len(chunk) <= 1:
            total = sum(HelpPlugin._estimate_group_height(g) for g in chunk)
            return max(260, min(total + _PAGE_CHROME_HEIGHT, _IMAGE_MAX_HEIGHT))
        col_h = [0, 0]
        for g in chunk:
            idx = 0 if col_h[0] <= col_h[1] else 1
            col_h[idx] += HelpPlugin._estimate_group_height(g)
        return max(320, min(max(col_h) + _PAGE_CHROME_HEIGHT, _IMAGE_MAX_HEIGHT))

    @classmethod
    def _render_plugin_card_html(cls, plugin_name: str, info: dict) -> str:
        """渲染单个插件的 HTML 卡片"""
        cat = str(info.get("category") or "其他")
        bg, fg, border = _CATEGORY_STYLES.get(cat, _DEFAULT_CATEGORY_STYLE)
        badge_html = (
            f'<span class="cat-badge" style="background:{bg};color:{fg};'
            f'border-color:{border}">{escape(cat)}</span>'
        )
        pdesc = str(info.get("description") or "").strip()
        pdesc_html = f'<div class="pdesc">{escape(pdesc)}</div>' if pdesc else ""

        rows: list[str] = []
        for cmd, aliases, desc, subs in info["commands"]:
            alias_html = ""
            if aliases:
                alias_tags = "".join(f'<span class="alias">/{escape(a)}</span>' for a in aliases)
                alias_html = f'<span class="aliases">{alias_tags}</span>'
            desc_html = f'<div class="desc">{escape(desc)}</div>' if desc else ""
            sub_html = ""
            if subs:
                sub_items = []
                for sub_name, sub_desc in subs:
                    sd = f'<span class="subdesc">{escape(sub_desc)}</span>' if sub_desc else ""
                    sub_items.append(
                        f'<div class="sub"><span class="subcmd">{escape(sub_name)}</span>{sd}</div>'
                    )
                sub_html = f'<div class="subs">{"".join(sub_items)}</div>'
            rows.append(
                '<div class="cmd-item">'
                f'<div class="cmd-head"><span class="cmd">/{escape(cmd)}</span>{alias_html}</div>'
                f"{desc_html}{sub_html}"
                "</div>"
            )
        return (
            '<div class="card">'
            f'<div class="card-head"><div class="pname">{escape(plugin_name)}</div>{badge_html}</div>'
            f"{pdesc_html}"
            f'<div class="cmd-list">{"".join(rows)}</div>'
            "</div>"
        )

    @classmethod
    def _build_help_html(
        cls,
        chunk: list[tuple[str, dict]],
        *,
        page: int = 1,
        total_pages: int = 1,
        total_plugins: int | None = None,
        total_commands: int | None = None,
    ) -> str:
        """构建对齐 Web UI 深海星空暗色风格的帮助卡片 HTML（双列均衡布局）"""
        p_count = total_plugins if total_plugins is not None else len(chunk)
        c_count = (
            total_commands
            if total_commands is not None
            else sum(len(info["commands"]) for _, info in chunk)
        )
        page_pill = (
            f'<span class="meta-pill page-pill">第 {page} / {total_pages} 页</span>'
            if total_pages > 1
            else ""
        )

        if len(chunk) == 1:
            name, info = chunk[0]
            body_html = f'<div class="grid single">{cls._render_plugin_card_html(name, info)}</div>'
        else:
            # 贪心平衡左右两列，避免一侧长一侧空
            left: list[str] = []
            right: list[str] = []
            lh = rh = 0
            for name, info in chunk:
                card_html = cls._render_plugin_card_html(name, info)
                h = cls._estimate_group_height((name, info))
                if lh <= rh:
                    left.append(card_html)
                    lh += h
                else:
                    right.append(card_html)
                    rh += h
            body_html = (
                '<div class="grid two-col">'
                f'<div class="col">{"".join(left)}</div>'
                f'<div class="col">{"".join(right)}</div>'
                "</div>"
            )

        return (
            '<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
            "*{box-sizing:border-box;margin:0;padding:0;}"
            "html,body{background:#0b0f1a;color:#e2e8f0;"
            'font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC","Segoe UI",sans-serif;'
            "-webkit-font-smoothing:antialiased;}"
            ".shell{padding:28px 30px 24px;"
            "background:radial-gradient(ellipse at 12% 0%,rgba(56,189,248,0.14) 0%,transparent 48%),"
            "radial-gradient(ellipse at 88% 4%,rgba(192,132,252,0.11) 0%,transparent 46%),"
            "radial-gradient(ellipse at 50% 100%,rgba(251,191,36,0.08) 0%,transparent 50%),#0b0f1a;}"
            ".header{display:flex;align-items:center;justify-content:space-between;gap:16px;"
            "padding-bottom:18px;margin-bottom:20px;"
            "border-bottom:1px solid rgba(148,163,184,0.16);}"
            ".brand{display:flex;align-items:center;gap:12px;}"
            ".brand-dot{width:10px;height:32px;border-radius:6px;"
            "background:linear-gradient(180deg,#38bdf8,#fbbf24);}"
            ".title{font-size:24px;font-weight:700;letter-spacing:0.6px;color:#f8fafc;line-height:1.2;}"
            ".subtitle{font-size:12px;color:#94a3b8;margin-top:3px;}"
            ".meta{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}"
            ".meta-pill{font-size:12px;font-weight:500;color:#cbd5e1;padding:5px 11px;"
            "border-radius:999px;background:rgba(30,41,59,0.75);"
            "border:1px solid rgba(148,163,184,0.2);}"
            ".page-pill{color:#fbbf24;border-color:rgba(251,191,36,0.35);"
            "background:rgba(251,191,36,0.1);}"
            ".grid.two-col{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;"
            "align-items:start;}"
            ".grid.single{display:block;}"
            ".col{display:flex;flex-direction:column;gap:16px;}"
            ".card{background:linear-gradient(180deg,rgba(22,31,52,0.92),rgba(15,23,42,0.92));"
            "border:1px solid rgba(148,163,184,0.16);border-radius:14px;padding:16px 18px;"
            "box-shadow:0 8px 24px rgba(2,6,23,0.35);}"
            ".card-head{display:flex;align-items:center;justify-content:space-between;gap:10px;}"
            ".pname{font-size:17px;font-weight:700;color:#f8fafc;letter-spacing:0.3px;}"
            ".cat-badge{font-size:11px;font-weight:600;padding:2px 9px;border-radius:999px;"
            "border:1px solid transparent;white-space:nowrap;}"
            ".pdesc{font-size:12px;color:#94a3b8;margin-top:4px;line-height:1.45;}"
            ".cmd-list{margin-top:12px;display:flex;flex-direction:column;gap:10px;}"
            ".cmd-item{padding-top:10px;border-top:1px solid rgba(148,163,184,0.1);}"
            ".cmd-item:first-child{padding-top:2px;border-top:none;}"
            ".cmd-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}"
            ".cmd{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;"
            "font-size:13px;font-weight:600;color:#7dd3fc;background:rgba(56,189,248,0.12);"
            "border:1px solid rgba(56,189,248,0.24);padding:2px 8px;border-radius:6px;}"
            ".aliases{display:inline-flex;gap:5px;flex-wrap:wrap;}"
            ".alias{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;"
            "font-size:11px;color:#94a3b8;background:rgba(148,163,184,0.1);"
            "padding:1px 6px;border-radius:5px;}"
            ".desc{font-size:13px;color:#cbd5e1;margin-top:5px;line-height:1.5;word-break:break-word;}"
            ".subs{margin-top:7px;padding:6px 10px;border-left:2px solid rgba(56,189,248,0.32);"
            "background:rgba(15,23,42,0.5);border-radius:0 8px 8px 0;"
            "display:flex;flex-direction:column;gap:4px;}"
            ".sub{display:flex;align-items:baseline;gap:8px;font-size:12px;line-height:1.45;}"
            ".subcmd{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;"
            "color:#93c5fd;font-weight:500;white-space:nowrap;flex-shrink:0;}"
            ".subdesc{color:#94a3b8;word-break:break-word;}"
            ".footer{margin-top:20px;padding-top:14px;border-top:1px solid rgba(148,163,184,0.12);"
            "display:flex;justify-content:space-between;align-items:center;gap:12px;"
            "font-size:12px;color:#64748b;}"
            ".footer code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;"
            "color:#94a3b8;background:rgba(148,163,184,0.1);padding:1px 5px;border-radius:4px;}"
            '</style></head><body><div class="shell">'
            '<div class="header">'
            '<div class="brand"><div class="brand-dot"></div>'
            '<div><div class="title">Qingci-Bot CE · 命令帮助</div>'
            '<div class="subtitle">当前身份可用命令总览</div></div></div>'
            f'<div class="meta"><span class="meta-pill">{p_count} 个插件</span>'
            f'<span class="meta-pill">{c_count} 条命令</span>{page_pill}</div>'
            "</div>"
            f"{body_html}"
            '<div class="footer">'
            "<span>发 <code>/help 插件名</code> 或 <code>/help 命令</code> 查看可复制详情</span>"
            "<span>发 <code>/whoami</code> 查看身份与权限</span>"
            "</div>"
            "</div></body></html>"
        )

    @staticmethod
    def _schedule_cleanup(path: Any) -> None:
        """延迟删除渲染临时文件（消息发送完成后清理，防磁盘残留）"""
        import os

        def _cleanup() -> None:
            try:
                os.remove(str(path))
            except OSError:
                pass

        try:
            asyncio.get_running_loop().call_later(_TMP_RETENTION, _cleanup)
        except RuntimeError:
            pass  # 无运行事件循环时交由系统临时目录回收

    # ---- 文本兜底（方案 A + C） ----

    @classmethod
    def _build_help_text(cls, plugin_commands: dict[str, dict]) -> str:
        """纯文本输出（渲染不可用时的兜底）；行数超阈值折叠为仅命令名"""
        sorted_plugins = cls._sorted_plugins(plugin_commands)
        total_rows = sum(len(info["commands"]) for _, info in sorted_plugins)
        folded = total_rows > _TEXT_FOLD_LIMIT

        lines: list[str] = ["可用命令:"]
        current_category: str | None = None
        for plugin_name, info in sorted_plugins:
            category = info["category"] or "未分类"
            if category != current_category:
                current_category = category
                lines.append(f"\n━━━ {current_category} ━━━")
            cmds = info["commands"]
            if not cmds:
                continue
            lines.append(f"  [{plugin_name}]")
            for cmd, aliases, desc, subs in cmds:
                if folded:
                    lines.append(f"    /{cmd}")
                    continue
                alias_part = f"（别名：{'/'.join(aliases)}）" if aliases else ""
                suffix = f" - {desc}" if desc else ""
                lines.append(f"    /{cmd}{alias_part}{suffix}")
                for sub_name, sub_desc in subs:
                    sub_suffix = f" - {sub_desc}" if sub_desc else ""
                    lines.append(f"        {sub_name}{sub_suffix}")
        if folded:
            lines.append("\n（命令较多已折叠，可用 /help <插件名> 查看单个插件）")
        return "\n".join(lines)
