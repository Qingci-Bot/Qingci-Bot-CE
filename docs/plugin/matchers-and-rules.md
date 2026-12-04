# 匹配器、规则与多平台消息

> 返回 [插件开发总览](./README.md) · 下一篇：[生命周期、依赖注入与协作](./lifecycle-and-di.md)

## Matcher / Rule / Permission

**核心概念：**

- **Matcher**：绑定 handler + rule + permission + priority 的匹配单元

- **Rule**：消息匹配规则（前缀/命令/正则等），支持 `&`/`|`/`~` 组合

- **Permission**：权限检查（管理员/私聊/群聊等），支持 `&`/`|`/`~` 组合

- **MatcherContext**：增强版 MessageContext，额外注入 `bot`/`plugin`/`matcher` + `command`/`args`/`match`

**工厂函数：**

| 函数                                                                                                            | 说明                                                                               |
| ------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| `on_message(rule, permission, priority, block, temp)`                                                         | 通用消息匹配器                                                                          |
| `on_command(cmd, rule, permission, priority, block, temp, aliases, subcommands, args_schema, hidden_in_help)` | 命令匹配器（自动解析参数到 `ctx.args`；支持别名 / 子指令 / 类型化参数；`hidden_in_help=True` 不进 `/help` 列表） |
| `on_startswith(prefix, ...)`                                                                                  | 前缀匹配器                                                                            |
| `on_keyword(keywords, ...)`                                                                                   | 关键词匹配器                                                                           |
| `on_notice(rule, priority, block, temp)`                                                                      | 通知事件匹配器                                                                          |
| `on_request(rule, priority, block, temp)`                                                                     | 请求事件匹配器                                                                          |

**一次性匹配器（temp=True）**：匹配执行后自动从所属插件移除，适用于"等待下一次对话"等只应触发一次的场景，例如"输入数字确认操作"：

```python
self.matchers.append(on_command("confirm", temp=True)(self._confirm))
```

**内置 Rule：** `startswith` / `endswith` / `fullmatch` / `contains` / `regex` / `command` / `subcommand` / `to_me` / `is_private` / `is_group` / `keyword` / `rate_limit`

**内置 Permission：** `EVERYONE` / `SUPERUSER` / `ADMIN` / `PRIVATE` / `GROUP` / `MEMBER` / `USER(ids)` / `GROUP_MEMBER(ids)`

> 权限分两级：`SUPERUSER` = 超级管理员（唯一，`config.yaml` 的 `bot.super_admin`）；`ADMIN` = 普通管理员（多个，`bot.admin_users`，超级管理员自动继承普通管理员权限）。两者与黑白名单均以**平台无关字符串 ID** 配置（如 QQ 号 / Telegram 用户 ID），`USER(ids)` / `GROUP_MEMBER(ids)` 的 ID 参数支持数字或字符串（内部归一为字符串比较），多平台插件无需区分 ID 类型。

## MatcherContext 字段

继承自 `MessageContext`，额外字段：

| 字段                  | 类型                    | 说明                                             |
| ------------------- | --------------------- | ---------------------------------------------- |
| `ctx.bot`           | `QingciBot`           | Bot 实例（供模块级 handler 访问依赖）                      |
| `ctx.plugin`        | `PluginBase`          | 当前插件实例                                         |
| `ctx.matcher`       | `Matcher`             | 当前匹配器                                          |
| `ctx.command`       | `str`                 | 匹配到的命令名（`command` 规则写入）                        |
| `ctx.args`          | `str`                 | 命令参数 / 前缀后的剩余文本                                |
| `ctx.match`         | `re.Match`            | 正则匹配结果（`regex` 规则写入）                           |
| `ctx.subcommand`    | `str`                 | 子指令名（`subcommand` 规则写入，如 `admin ban` 中的 `ban`） |
| `ctx.parsed_args`   | `dict`                | `args_schema` 类型化解析后的命令参数字典                    |
| `ctx.session`       | `Session \| None`     | 会话阶梯句柄（多轮交互，`pause`/`finish`/`reject`）；仅调度注入时非空，**使用前需判空** |
| `ctx.session_state` | `SessionStateManager` | TTL 会话状态（`get`/`set` 等）                        |
| `ctx.event`         | `NoticeEvent`         | 类型化事件对象（notice/request 事件注入，消息事件为 None）        |

基础字段（同 MessageContext）：`type` / `detail_type` / `event_id`（v12 事件标识）/ `raw_event` / `message_type` / `sub_type` / `message_id` / `user_id` / `group_id` / `self_id` / `channel_id` / `guild_id` / `plain_text` / `raw_message` / `segments`（v12 标准段数组）/ `is_at_bot` / `at_list` / `images` / `sender` / `platform`

> **多平台说明**：`platform` 为来源平台标识（如 `"onebot"` / `"telegram"`），由适配器在事件入口归一化为 OneBot 12 时注入。`type`/`detail_type` 为 v12 事件标识（如 `type="message", detail_type="private"`）；`post_type`/`message_type` 由 v12 字段派生，保留供存量插件读取。插件/命令无需感知来源平台——同一套 Matcher/Rule/Permission 逻辑基于统一事件模型自动适用于所有已接入平台；回复由框架按 `ctx.platform` 路由回对应适配器。默认（OneBot）环境下该字段为 `"onebot"`。平台差异与 Telegram 特有扩展事件详见「多平台插件开发（QQ / Telegram）」。
>
> **v12 消息段访问**：`ctx.segments` 为 OneBot 12 标准段数组（`{type, data}`，媒体用 `file_id`）；`ctx.message` 为 SDK `Message` 容器（`extract_plain_text()` / `mentions()` / `images()` / `first_reply()` / `as_dicts()` / `as_v11()`）；`ctx.as_v12_segments()` / `ctx.as_v11_segments()` 提供 v12/v11 视图。

## 注册方式

**方式一：插件内注册（推荐，可访问 self）**

```python
from bot.plugin.base import PluginBase
from bot.plugin.matcher import on_command, MatcherContext
from bot.plugin.permission import SUPERUSER


class MyPlugin(PluginBase):
    name = "my_plugin"

    async def on_load(self):
        # 注册 Matcher，handler 为 self 的方法
        self.matchers.append(on_command("ping", permission=SUPERUSER)(self._handle_ping))

    async def _handle_ping(self, ctx: MatcherContext) -> str:
        return "pong!"

    async def on_unload(self):
        pass
```

**方式二：模块级装饰器（PluginManager 自动收集）**

```python
from bot.plugin.matcher import on_command, MatcherContext


@on_command("ping")
async def ping_handler(ctx: MatcherContext) -> str:
    return "pong"
```

## 指令系统增强（别名 / 子指令 / 类型化参数 / help 可见性）

`on_command` 提供以下能力，更灵活地组织命令：

**命令别名（aliases）：** 同一命令多个触发词，`ctx.command` 为实际命中的词。

```python
@on_command("weather", aliases=("天气", "tq"))
async def weather(ctx: MatcherContext) -> str:
    return f"查询天气：{ctx.args}"


# /weather 北京 与 天气 北京 均触发
```

**子指令（subcommands）：** 将一组相关命令组织到父指令下，父指令不含子指令时匹配，`"父 子 [参数]"` 路由到对应子指令 handler。

```python
@on_command(
    "admin",
    subcommands={
        "ban": _ban,
        "unban": _unban,
    },
)
async def admin(ctx: MatcherContext) -> str:
    return "子指令: ban/unban"


async def _ban(ctx: MatcherContext) -> str:
    return f"已封禁 {ctx.args}"  # ctx.args 为子指令后的剩余参数
```

父指令自动排除已声明的子指令（不会拦截 `admin ban xx`），子指令消息必然命中对应子指令 Matcher。

**类型化参数（args\_schema）：** 按空白切分 `ctx.args` 并按类型转换，结果注入 handler 同名形参。类型转换失败保留原字符串，不崩溃。

```python
@on_command("weather", args_schema={"city": str, "days": int})
async def weather(ctx: MatcherContext, city: str = "", days: int = 1) -> str:
    return f"{city}: {days} 天预报"


# /weather 北京 3 -> city="北京"（str），days=3（int），输出 "北京: 3 天预报"
```

**help 可见性（hidden\_in\_help）：** 置 `True` 的命令（如内部/调试命令）不出现在宿主的 `/help` 列表（SDK v1.13.5+）。命令别名会随 `/help`（文本与图片）一并展示。

```python
@on_command("debug", hidden_in_help=True)
async def debug(ctx: MatcherContext) -> str:
    return "内部调试命令，不在 /help 显示"
```

上述能力可自由组合。

## 调度顺序

1. Bot 收到消息 → Dispatcher 解析为 `MessageContext`
2. 收集所有 Matcher，按 `priority` 升序排序（越小越先执行）
3. 依次检查每个 Matcher 的 `permission` 和 `rule`
4. 匹配成功则执行 `handler`：

   - 返回非 `None`（回复文本）→ 发送回复，**停止整个分发链**

   - 返回 `None` + `block=True` → 停止后续 Matcher

   - 返回 `None` + `block=False` → 继续下一个 Matcher
5. 所有 Matcher 都未匹配 → 回退到旧式 `on_message`（跳过已注册 Matcher 的插件）

## 优先级与阻塞控制

```python
# priority 越小越先执行（默认 1）
# block=True（默认）匹配后停止后续 Matcher
# block=False 允许后续 Matcher 继续匹配


@on_command("ping", priority=1, block=True)
async def ping(ctx: MatcherContext) -> str:
    return "pong"


@on_message(rule=keyword("天气"), priority=10, block=False)
async def weather_log(ctx: MatcherContext) -> None:
    # 仅记录，不回复，不阻塞后续处理
    await self.db.save_message(...)
```

> **兼容性说明**：此前实现与文档不一致（实际为大者优先），本次已修正为与文档一致的升序匹配。
> 内置插件中 admin（priority=1）先于 chat（priority=50）执行。
> 外部插件开发者若此前依赖旧的"大者优先"实际顺序，请自查 priority 配置。

## 消息构造（SDK 类型化消息段）

**推荐使用 OneBot 12 标准消息段**（`qingci_plugin_sdk.segments`），媒体统一以 `file_id` 引用：

```python
from qingci_plugin_sdk.segments import Message, MessageSegment

# 回复 + @ + 文本 + 图片 组合（OneBot 12 段）
msg = Message(
    [
        MessageSegment.reply(ctx.message_id),
        MessageSegment.mention(ctx.user_id),
        MessageSegment.text("请看这张图："),
        MessageSegment.image("file_id_xxx"),
    ]
)
# as_dicts() 返回标准 v12 段数组，直接作为发送动作参数
await self.connection.send_msg("group", ctx.group_id, msg.as_dicts())
```

支持的标准消息段：`text` / `mention` / `mention_all` / `image` / `voice` / `audio` / `video` / `file` / `reply` / `location`。`Message.extract_plain_text()` 提取纯文本，`Message.from_raw()` 自动识别 v11/v12 段。

> **兼容说明**：发送接口（`send_msg` / `send_group_msg` / `send_private_msg` / `call_api` 的 `message` 参数）同时接受**纯文本字符串** / **v11 段数组** / **v12 段数组**。发往 OneBot-11 协议端时由 `bot/core/message.py` 的 `segments_to_cq` 将 v12 段自动转为 CQ 码（`mention`→`[CQ:at]`、`voice`→`[CQ:record]`、`reply`→`[CQ:reply]` 等）。`bot/core/message.py` 的旧 `Message`/`MessageSegment` 仅保留给 OneBot-11 平台路径，新插件请统一使用 SDK 段：
>
兼容用法（把收到的 v12 段转成 v11 视图）：

```python
from qingci_plugin_sdk.segments import segments_to_v11

# ctx.segments 是收到的完整 v12 段数组
v11_segments = segments_to_v11(ctx.segments)
```

## 多平台插件开发（QQ / Telegram）

内核统一采用 **OneBot 12 事件模型**，QQ（OneBot 11/12 协议端）与 Telegram 的事件在入口由各自适配器归一化为同一套内部事件，因此**插件对来源平台完全无感知**——同一份插件代码在 QQ 和 Telegram 实例上零改动即可运行，无需任何平台分支。

**为什么一样：**

- 插件 API 一致：`PluginBase` / `Matcher` / `Permission` / `Rule` / `MessageContext` 与平台无关

- 事件模型一致：`type` / `detail_type` / `{type, data}` 消息段，媒体以 `file_id` 引用

- 发送一致：`send_msg` / `send_group_msg` / `send_private_msg` 接受 v12 段数组，回复按 `ctx.platform` 自动路由回对应适配器

- 权限一致：`super_admin` / `admin_users` 等以平台无关字符串 ID 配置

**平台差异对照：**

| 维度           | QQ（OneBot 11/12）        | Telegram                                                                     |
| ------------ | ----------------------- | ---------------------------------------------------------------------------- |
| 标准 notice 事件 | 完整（撤回/禁言/poke/好友添加/上传等） | 仅成员进出群、管理员变更被归一化                                                             |
| 平台特有扩展事件     | 无                       | `message_edited` / `callback_query` / `message_reaction`（用 `on_notice()` 消费） |
| 群聊触发         | 默认直接响应                  | 需 `@Bot` 提及（at 触发模式），私聊天然放行                                                  |
| 媒体段映射        | `face`/`record` 等 QQ 段  | `photo→image`、`voice→voice`、`video→video`                                    |
| 图片交给大模型     | `get_image` 直接返回 URL | 适配器把 `get_image`/`get_file` 映射为 Telegram `getFile`，下载后以 base64 交给 `resolve_images`；**超过 Bot API 20 MB 下载上限的文件取不到**（跳过该图） |
| 回调按钮         | 无                       | `callback_query` 需 `call_api("answer_callback_query")` 应答                    |
| 发送者字段        | `nickname`/`card`       | `first_name`/`username`                                                      |

**Telegram 特有扩展事件**（QQ 无对应事件，均以扩展 notice `detail_type` 承载，插件用 `on_notice()` 消费）：

| detail\_type       | 说明                                                                               | SDK 类型化事件            |
| ------------------ | -------------------------------------------------------------------------------- | -------------------- |
| `message_edited`   | 消息被编辑（携带新文本 `alt_message` 与 v12 段数组，不触发消息回复）                                     | `MessageEditedEvent` |
| `callback_query`   | 内联按钮回调（携带 `data` / `callback_query_id`，可 `call_api("answer_callback_query")` 应答） | `NoticeEvent`        |
| `message_reaction` | 消息表情反应（新/旧表情列表，`sub_type` 区分 add/remove/change）                                  | `NoticeEvent`        |

**实践建议：**

- 写**通用插件**时只依赖 v12 标准事件与消息段，QQ / Telegram 直接通用

- 只有做平台特有功能（如监听消息编辑、内联按钮回调）时才用扩展事件，并建议用 `ctx.platform` 判断来源，避免在 QQ 上误触发：

```python
from qingci_plugin_sdk import on_notice, MatcherContext, MessageEditedEvent


@on_notice()
async def on_edited(ctx: MatcherContext, event: MessageEditedEvent) -> str | None:
    if ctx.platform != "telegram":
        return None  # 仅 Telegram 有消息编辑事件
    return f"你刚刚把消息改成了：{event.alt_message}"
```

**跨协议动作与能力约定**：

- **发消息一律用** **`send_msg`（或** **`ctx.send`）**，不要用裸 `call_api("send_private_msg" / "send_message")` 动作名——三端动作命名空间不同（OB11 无 `send_message`、OB12 无 `send_private_msg`、Telegram 透传的是 camelCase 方法名），没有跨端通用的动作名。`send_msg` 是唯一跨平台安全的发送入口。

- **`call_api`** **动作名先经** **`_api_action`** **映射**：OB12 会把 v11 便捷动作名（`set_group_kick` 等）映射到 v12 点分命名空间（`group.kick`），OB11 原样透传。插件以 v11 动作名调用时三端行为一致。

- **Telegram 不支持群管/成员动作**：`set_group_*`、`get_group_member_*` 等会抛 `NotImplementedError`（而非透传成小写方法名 404）。依赖群管/成员信息的插件（入群欢迎、管理员指令、成员统计）需自行处理 Telegram 平台缺失。

- **不要依赖私聊** **`sub_type`** **做路由**：三端语义不同（OB11 真实 `friend/group/temp/other`、OB12 原生无 `sub_type`、Telegram 固定 `friend`）。私聊判断统一用 `ctx.message_type == "private"`。

- **`mention`** **段在 Telegram 降级为可见文本** `@<id>`（不触发真实 @ 通知，OB11/12 为真实 @）；`reply` 段的非数字 `message_id`（OB12 字符串 id / 派生 id）在 Telegram 会被静默丢弃引用。跨平台提及/引用不可靠，插件不应依赖这两者在 Telegram 上触发通知或精确引用。

## 会话阶梯（多轮交互）

`ctx.session_state` 是「按会话存键值」，适合表单式的零散状态；需要**一个 handler 跨多轮续接**时用
`ctx.session`（会话阶梯）：handler 调 `pause` 挂起，用户下一条消息会再次进入同一 handler，
直到 `finish` 或 `reject`。

```python
from bot.plugin.matcher import MatcherContext, on_command


@on_command("wizard")
async def wizard(ctx: MatcherContext) -> None:
    # ctx.session 为 Session | None（仅调度注入时非空），先判空
    if ctx.session is None:
        return

    step = getattr(ctx.session, "step", "ask_name")
    if step == "ask_name":
        ctx.session.step = "ask_age"  # 跨轮状态：挂在 session 上即可保留
        await ctx.session.pause("请输入你的名字：")
    if step == "ask_age":
        ctx.session.name = ctx.plain_text
        ctx.session.step = "done"
        await ctx.session.pause(f"你好 {ctx.session.name}，请输入你的年龄：")

    ctx.session.age = ctx.plain_text
    await ctx.session.finish(f"向导完成：{ctx.session.name}，{ctx.session.age}岁")
```

| 方法 | 行为 |
|------|------|
| `await ctx.session.send(text)` | 发送文本但不结束，handler 继续执行 |
| `await ctx.session.pause(text)` | 发送文本并挂起，下一条同会话消息续接同一 handler（跳过命令前缀规则） |
| `await ctx.session.finish(text)` | 发送文本并结束阶梯，不再续接 |
| `await ctx.session.reject(text)` | 发送文本，拒绝当前输入并继续等待（可用于输入校验） |

- 阶梯按会话隔离（私聊按用户、群聊按「群号 + 用户」），默认 300 秒超时；插件卸载/禁用时自动清理
- 跨轮状态直接挂在 `ctx.session` 上（`ctx.session.任意属性 = 值`），SDK 已声明 `__getattr__`/`__setattr__`，类型检查不会报错
- 提示文本走**主动发送**通道，handler 正常 `return` 的文本走**回复**通道

> 完整说明与更多示例见 SDK 文档 `Plugins-SDK/docs/PLUGIN_GUIDE.md` 的「会话阶梯（多轮交互）」章节。

## 示例一：命令匹配 + 权限控制

```python
# plugins/greet.py
from bot.plugin.base import PluginBase
from bot.plugin.matcher import on_command, MatcherContext
from bot.plugin.permission import SUPERUSER


class GreetPlugin(PluginBase):
    name = "greet"
    version = "1.0.0"
    description = "问候插件（管理员专属）"

    async def on_load(self):
        # /greet <名字> -> 你好，<名字>！
        self.matchers.append(on_command("greet", permission=SUPERUSER)(self._greet))

    async def on_unload(self):
        pass

    async def _greet(self, ctx: MatcherContext) -> str:
        name = ctx.args.strip() or "朋友"
        return f"你好，{name}！"
```

## 示例二：前缀匹配 + Rule 组合

```python
# plugins/translator.py
from bot.plugin.base import PluginBase
from bot.plugin.matcher import on_startswith, MatcherContext
from bot.plugin.rule import is_group  # 仅群聊触发


class TranslatorPlugin(PluginBase):
    name = "translator"
    version = "1.0.0"
    description = "中英互译（前缀 翻译 触发，仅群聊）"

    async def on_load(self):
        self.matchers.append(on_startswith("翻译", rule=is_group())(self._translate))

    async def on_unload(self):
        pass

    async def _translate(self, ctx: MatcherContext) -> str:
        text = ctx.args.strip()  # startswith 规则自动去除前缀，剩余文本存入 args
        if not text:
            return "请输入要翻译的内容，如：翻译 hello"

        reply = await self.llm.chat(
            message=f"请将以下内容翻译为{'中文' if any(c.isascii() for c in text) else '英文'}：{text}",
            message_type=ctx.message_type,
            group_id=ctx.group_id,
            user_id=ctx.user_id,
        )
        return reply
```

## 示例三：正则匹配 + 关键词

```python
# plugins/reminder.py
import re
from bot.plugin.base import PluginBase
from bot.plugin.matcher import on_message, MatcherContext
from bot.plugin.rule import regex, keyword


class ReminderPlugin(PluginBase):
    name = "reminder"
    version = "1.0.0"
    description = "提醒插件（正则提取时间）"

    async def on_load(self):
        # 匹配 "提醒我 X 点 Y 分"
        self.matchers.append(on_message(rule=regex(r"提醒我.*?(\d+)点(\d+)分"))(self._set_reminder))
        # 匹配包含 "提醒" 关键词
        self.matchers.append(on_message(rule=keyword("提醒"))(self._hint))

    async def on_unload(self):
        pass

    async def _set_reminder(self, ctx: MatcherContext) -> str:
        hour = ctx.match.group(1)
        minute = ctx.match.group(2)
        return f"已设置 {hour}:{minute} 的提醒"

    async def _hint(self, ctx: MatcherContext) -> str:
        return "格式：提醒我 X 点 Y 分"
```

## 示例四：通知事件处理

```python
# plugins/welcome.py
from bot.plugin.base import PluginBase
from bot.plugin.matcher import on_notice, MatcherContext
from qingci_plugin_sdk.events import GroupIncreaseNotice
from qingci_plugin_sdk.segments import Message, MessageSegment


class WelcomePlugin(PluginBase):
    name = "welcome"
    version = "1.0.0"
    description = "新人入群欢迎"

    async def on_load(self):
        self.matchers.append(on_notice()(self._on_group_increase))

    async def on_unload(self):
        pass

    async def _on_group_increase(self, ctx: MatcherContext, event: GroupIncreaseNotice) -> None:
        """类型化通知事件注入：勿再手写 notice_type / detail_type 判断，直接读字段"""
        msg = Message(
            [
                MessageSegment.mention(event.user_id),  # v12 mention 段（@ 新人）
                MessageSegment.text(" 欢迎加入本群！"),
            ]
        )
        # send_group_msg 接受文本 / v11 段 / v12 段数组（此处传 v12 段，自动转 CQ 发送）
        await self.connection.send_group_msg(event.group_id, msg.as_dicts())
```

> 通知事件统一由 SDK 类型化（`GroupIncreaseNotice` 等）：handler 声明对应事件的类型注解即自动注入，无需手写 `notice_type` / `detail_type` 判断。框架内核为 OneBot 12 事件模型，但 `send_group_msg`/`send_private_msg` 等便捷发送仍接受 v12 段数组并自动转为平台 CQ 码，插件无需关心 v11/v12 差异。

## 示例五：旧式 on\_message（向后兼容，已弃用）

旧式插件无需改动，继续工作；但 `on_message`/`on_notice`/`on_request` 已标记 **deprecated**，新插件请优先使用 Matcher（`on_message(rule=...)` 装饰器等）：

```python
# plugins/pingpong.py
from bot.plugin.matcher import on_message  # 装饰器位于 bot.plugin.matcher（转发 SDK）
from bot.plugin.base import PluginBase
from qingci_plugin_sdk.context import (
    MessageContext,
)  # 或 bot.core.dispatcher.MessageContext（转发同一类型）


# 新式（推荐）：Matcher 方式
@on_message(rule=lambda bot, event, ctx: ctx.plain_text == "ping")
async def ping(ctx: MessageContext) -> str:
    return "pong!"


# 旧式（兼容，deprecated）：重写 on_message
class PingPongPlugin(PluginBase):
    name = "pingpong"
    version = "1.0.0"
    description = "Ping-Pong 响应"

    async def on_load(self):
        pass

    async def on_unload(self):
        pass

    async def on_message(self, ctx: MessageContext) -> str | None:
        if ctx.plain_text == "ping":
            return "pong!"
        return None
```

> 注意：`MessageContext` 现由 SDK 定义（`qingci_plugin_sdk.context`），主项目 `bot.core.dispatcher` 为转发导出，两者是同一类型，任意导入路径均可。
