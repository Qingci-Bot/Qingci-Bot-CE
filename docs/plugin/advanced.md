# 插件进阶能力与扩展

> 返回 [插件开发总览](./README.md) · 上一篇：[生命周期、依赖注入与协作](./lifecycle-and-di.md) · 下一篇：[插件测试（TestBot）](./testing.md)

## 插件级 LLM 工具声明（@llm\_tool）

插件可用 `@llm_tool` 装饰器直接注册 Function Calling 工具，让插件参与 LLM 推理，构建「LLM 原生插件」。工具在插件加载时自动注册到全局 `ToolRegistry`，卸载时自动注销。

```python
from qingci_plugin_sdk import llm_tool  # 推荐（与独立 SDK 插件一致）
# 或 from bot.plugin.llm_tool import llm_tool（转发同一机制，二者等价）


# 简写：描述取函数 docstring，参数由调用方/模型推断
@llm_tool(description="查询城市天气")
def get_weather(city: str = "北京") -> str:
    return f"{city}: 晴 25°C"


# 完整：显式声明标准 JSON Schema 参数
@llm_tool(
    name="sum",
    description="计算两个整数之和",
    parameters={
        "type": "object",
        "properties": {
            "a": {"type": "integer", "description": "加数"},
            "b": {"type": "integer", "description": "加数"},
        },
        "required": ["a", "b"],
    },
)
def add(a: int, b: int) -> int:
    return a + b
```

- 工具注册名自动加插件名前缀（`<plugin>_<工具名>`），避免跨插件冲突；如上方 `get_weather` 在 `weather` 插件中注册为 `weather_get_weather`

- 需在插件的 `__init__.py` 模块中使用（模块级装饰器，随插件加载收集）

- 插件卸载时框架自动从 `ToolRegistry` 注销其全部工具

- 工具实际参与调用需 `config.yaml` 中 `llm.enable_tools` 开启

### 会话上下文与富媒体工具附件（`ChatCallContext`）

在 `llm.chat()` / `llm.chat_stream()` 调用期间，框架通过 `ContextVar` 向 Function Calling 工具暴露当前会话上下文与富媒体附件通道（`bot/llm/tools.py`）：

```python
from bot.llm import add_reply_attachment, get_current_chat_context


async def my_media_tool(prompt: str) -> str:
    ctx = get_current_chat_context()
    # 按 ctx.user_id / ctx.group_id / ctx.platform 做用户与群组隔离（不要把 user_id 暴露给模型参数）
    if ctx is not None:
        add_reply_attachment({"type": "image", "data": {"file": "base64://..."}})
        return "图片已生成并附带在本次回复中。"
    return "图片已生成。"
```

- **用户/群组隔离**：`memory_*`、`reminder_*` 与 `kb_search` 均从 `get_current_chat_context()` 自动绑定 `user_id` / `group_id`，避免提示词注入导致跨用户或跨群越权读写。
- **富媒体直出（v12 消息段）**：通过 `add_reply_attachment()` 挂载的图片/语音段随回复直接下发（上限 8 条），避免将原始 `base64://` 塞进模型上下文；ChatLab（`/api/ws/chat`）会自动推送 `type="attachment"` 帧并在气泡内渲染图片与音频控件。
- 已挂载语音段时，`chat` 插件会自动跳过该轮重复的自动 TTS。

## 插件级配置 UI（Config schema 自动生成）

插件定义 `Config` 内嵌类（pydantic `BaseModel`）后，框架自动将其导出为 JSON Schema，Web「插件管理」页据此**自动渲染配置表单**，无需编写任何前端代码。

```python
from pydantic import BaseModel


class MyPlugin(PluginBase):
    name = "my_plugin"

    class Config(BaseModel):
        greeting: str = "你好"
        max_length: int = 100
        verbose: bool = False
```

- 字段的 `default` / `description` / `required` 自动映射到表单（必填字段带 `*`，布尔渲染为开关，整数渲染为数字输入框）

- 保存后写入 `config.yaml` 的 `plugins.<name>` 节，并即时应用到 `self.plugin_config`

- 未定义 `Config` 时返回 `None`，前端不显示配置按钮

- 相关 API：`GET /api/plugin/{name}/config`（获取 schema + 当前值）、`PUT /api/plugin/{name}/config`（更新）

## 自动热重载（PluginWatcher）

开发期监听外部插件目录（`plugins/`）的 `.py` 文件变更并自动重载对应插件，改代码无需手动重载。生产环境建议关闭。

```yaml
# config.yaml
hot_reload:
  enabled: true     # 默认 false
  interval: 2.0     # 轮询间隔（秒）
```

- 按文件 mtime 检测变更与新增，命中已加载插件时自动 `reload`

- 若此前加载失败（记录在 `manager._load_errors` 中），文件变更会自动触发重试加载，方便开发期修错即生效

- 重载失败时旧插件保持生效，不影响运行

- 监听目录为 `app_root()/plugins/`，目录型（`__init__.py`）与文件型（`.py`）插件均支持

## 国际化（i18n）

插件可声明多语言翻译资源，通过 `self.i18n` / `self._` 使用。翻译文件约定为插件目录下的 `i18n/<locale>.json`：

```
plugins/my_plugin/
├── __init__.py
└── i18n/
    ├── zh-CN.json    # {"hello": "你好，{name}"}
    └── en-US.json    # {"hello": "Hello, {name}"}
```

```python
class MyPlugin(PluginBase):
    name = "my_plugin"

    async def on_message(self, ctx) -> str | None:
        return self._("hello", name=ctx.plain_text)  # 等价 self.i18n.t(...)
```

- 全局语言由 `config.yaml` 的 `lang` 字段控制（默认 `zh-CN`），Bot 启动时自动应用到所有插件

- 未命中的 key 原样返回，便于发现缺失资源而不崩溃

- 支持 `{placeholder}` 格式化；`self.i18n.load_dir()` 也可手动加载翻译目录

## 会话状态（SessionState / TTL 键值存储）

借鉴 NoneBot2 的 `session.state`，提供带过期时间的会话级临时键值存储，适用于多步骤对话、表单填写、等待确认等场景。

**在 handler 中通过** **`ctx.session_state`** **使用：**

```python
async def _handle_register(self, ctx: MatcherContext) -> str:
    step = ctx.session_state.get("step", "start")

    if step == "start":
        ctx.session_state.set("step", "waiting_name", ttl=300)
        return "请输入你的名字："

    if step == "waiting_name":
        ctx.session_state.set("name", ctx.plain_text, ttl=300)
        ctx.session_state.set("step", "waiting_age", ttl=300)
        return f"你好 {ctx.plain_text}，请输入你的年龄："

    if step == "waiting_age":
        name = ctx.session_state.get("name")
        return f"注册完成！{name}，{ctx.plain_text}岁"
```

**在插件中通过** **`self.session_state`** **使用：**

```python
# 按用户/群聊隔离
self.session_state.set("last_command", "ping", user_id=123, ttl=60)
last = self.session_state.get("last_command", user_id=123)

# 群聊共享状态
self.session_state.set("banned_keywords", ["广告"], group_id=456)
```

**会话键规则：**

| 场景    | 会话键                          |
| ----- | ---------------------------- |
| 私聊    | `private:{user_id}`          |
| 群聊+用户 | `group:{group_id}:{user_id}` |
| 群聊共享  | `group:{group_id}`           |
| 自定义   | `custom_key` 参数              |

**API 速查：**

| 方法                       | 说明             |
| ------------------------ | -------------- |
| `get(key, default)`      | 获取值，过期自动删除     |
| `set(key, value, ttl=0)` | 设置值，ttl=0 永不过期 |
| `pop(key, default)`      | 获取并删除键         |
| `expire(key, ttl)`       | 为已有键设置过期时间     |
| `ttl(key)`               | 获取键剩余过期时间（秒）   |
| `delete(key)`            | 删除键            |
| `clear()`                | 清空当前会话状态       |
| `keys()`                 | 返回所有有效键        |
| `items()`                | 返回所有有效键值对      |
| `count()`                | 获取有效键数量        |

**SessionStateManager 全局操作（需 await）：**

| 方法                                  | 说明             |
| ----------------------------------- | -------------- |
| `await stats()`                     | 获取统计信息（会话数、键数） |
| `await remove_session(user_id=...)` | 显式删除会话         |
| `await serialize()`                 | 序列化所有会话状态      |
| `await deserialize(data)`           | 从序列化数据恢复       |

## Web 管理页面（register\_page）

插件可注册自带的 Web 管理页面，入口自动显示在「插件管理」页面的插件卡片上，点击后右侧滑出抽屉 iframe 加载。

```python
class MyPlugin(PluginBase):
    name = "my_plugin"

    async def on_load(self):
        # 注册管理页面（static_dir 可选，默认自动探测插件目录下的 web/ 子目录）
        self.register_page("群排行", icon="📊", static_dir="/path/to/web/dist")
        self.register_page("成员管理", icon="👤")
```

**参数说明：**

| 参数           | 类型    | 说明                                                   |
| ------------ | ----- | ---------------------------------------------------- |
| `title`      | `str` | 页面标题，显示在按钮上                                          |
| `icon`       | `str` | 图标字符，可选，默认 `◇`                                       |
| `static_dir` | `str` | 静态文件目录的绝对路径，可选。省略时自动探测插件 `__init__.py` 同级的 `web/` 目录 |

**推荐目录结构：**

```
plugins/my_plugin/
├── __init__.py
├── plugin.json
└── web/               # ← register_page 自动探测此目录
    ├── index.html      # 入口页面
    ├── style.css
    └── app.js
```

**静态文件挂载：** 框架自动将 `web/` 目录挂载到 `/api/plugin-data/{plugin_name}/`，前端通过 iframe 加载。插件页面需预构建为纯静态 HTML/CSS/JS，不依赖框架前端构建链。

**安全边界（插件页面作者必读）：**

- 插件页面以**同源 iframe** 嵌入管理界面（`sandbox="allow-scripts allow-same-origin"` 组合在浏览器规范中等价于无沙箱），因此插件页面脚本与管理界面**同源、同权限**：理论上可访问同源的 localStorage（含浏览器端 API Key）与全部 `/api/*` 接口。框架已对插件页面响应注入 CSP（限制 `connect-src`/`form-action`/`object-src`、`frame-ancestors 'self'`）作为纵深防御，但**无法彻底消除该信任边界**。
- 这意味着：**安装第三方插件 = 信任该插件可执行任意后端代码，其 Web 页面亦然**。请只安装可信来源的插件；插件页面也不要引入不可信的第三方脚本。
- 若插件页面需要访问 `/api/*`，优先走「插件级 Web API」（见下一节）而非自行携带 token。

## 插件级 Web API（register\_api）

插件可注册 HTTP 接口（管理页面后端、数据查询等），框架统一挂载到 `/api/plugin-web/{plugin_name}/{path}`，鉴权对齐现有 API 体系（`X-API-Key`），无需引入独立服务。

```python
from fastapi.responses import JSONResponse


class MyPlugin(PluginBase):
    name = "my_plugin"

    async def on_load(self):
        # 简单 JSON 接口：返回 dict 自动序列化
        self.register_api("ranking", self._api_ranking, methods=["GET"], description="群排行")
        # 上传/复杂场景：直接返回 Response 对象
        self.register_api("backup", self._api_backup, methods=["POST"])
        # 自动带状态码：返回 (data, status) 二元组
        self.register_api("members/update", self._api_member_update, methods=["POST"])

    async def _api_ranking(self, request):
        # request 为 FastAPI Request：request.query_params / await request.json() 等
        return {"ranking": [1, 2, 3]}

    async def _api_backup(self, request):
        return JSONResponse({"ok": True})
```

**handler 契约：**

- 参数：`request`（FastAPI `Request`，可读 `query_params` / `headers`、`await request.json()` 取 JSON body、`await request.form()` 取上传文件）

- 返回值：`Response` 对象原样返回；`(data, status_code)` 二元组按 JSON 序列化并指定状态码；`dict` / `list` / `str` 自动 JSON 序列化

**参数说明：**

| 参数            | 类型          | 说明                                                                                 |
| ------------- | ----------- | ---------------------------------------------------------------------------------- |
| `path`        | `str`       | 相对路径（固定字面路径，不含 `{id}` 动态段；动态取值经 query 参数传递），如 `ranking`、`content-safety/terms/add` |
| `handler`     | `callable`  | 处理函数（见上方契约）                                                                        |
| `methods`     | `list[str]` | HTTP 方法列表，默认 `["GET"]`                                                             |
| `description` | `str`       | 接口描述（调试/文档用）                                                                       |

> 插件热重载/卸载后路由自动指向新实现或返回 404，插件禁用期间统一返回 `503`，无需重启服务。前端页面（`register_page`）可通过 `/api/plugin-web/{plugin_name}/...` 直接调用接口。

## 常用 OneBot API

通过 `self.connection.call_api(action, params)` 调用（任意 OneBot 标准动作透传）；高频群管理动作另有**便捷方法**（`self.connection.set_group_kick(...)` 等，OneBot 11/12 动作名自动映射，见下方）：

| 便捷方法                    | 参数                                                | 对应动作（v11 → v12）                                   |
| ----------------------- | ------------------------------------------------- | ------------------------------------------------- |
| `set_group_kick`        | `group_id`, `user_id`, `reject_add_request=False` | `set_group_kick` → `group.kick`                   |
| `set_group_ban`         | `group_id`, `user_id`, `duration=0`               | `set_group_ban` → `group.ban`                     |
| `set_group_whole_ban`   | `group_id`, `enable=True`                         | `set_group_whole_ban` → `group.whole_ban`         |
| `set_group_admin`       | `group_id`, `user_id`, `enable=True`              | `set_group_admin` → `group.set_admin`             |
| `set_group_card`        | `group_id`, `user_id`, `card=''`                  | `set_group_card` → `group.set_card`               |
| `set_group_name`        | `group_id`, `name`                                | `set_group_name` → `group.set_name`               |
| `get_group_member_list` | `group_id`                                        | `get_group_member_list` → `group.get_member_list` |
| `get_group_member_info` | `group_id`, `user_id`                             | `get_group_member_info` → `group.get_member_info` |

> 便捷方法定义在 `bot.core.platforms.base.PlatformAdapter`，插件经注入的 `self.connection`（OneBot 11/12 适配器）直接调用；OneBot 12 由 `_api_action` 自动映射为 v12 点分动作名，插件无需区分平台。

| Action             | 参数                                | 说明     |
| ------------------ | --------------------------------- | ------ |
| `send_msg`         | `user_id` / `group_id`, `message` | 发送消息   |
| `send_group_msg`   | `group_id`, `message`             | 发送群消息  |
| `send_private_msg` | `user_id`, `message`              | 发送私聊消息 |
| `delete_msg`       | `message_id`                      | 撤回消息   |
| `group_poke`       | `group_id`, `user_id`             | 戳一戳    |

## 命令管理

多个插件可能注册同名命令（如两个插件都注册 `/help`），调度时优先级高的胜出，其余被静默覆盖。框架提供命令管理能力，可在 WebUI 中查看冲突、禁用单条命令或调整优先级。

**命令冲突检测：**

插件管理页 →「命令管理」Tab 列出所有已注册命令。冲突命令行红色高亮 + ⚠ 标记，一目了然。

**权限等级显示：**

「命令管理」表格新增权限列，展示每条命令对应的权限等级（如「超级管理员」「管理员」「所有人」等）。`Permission` 的 `label` 为英文标识（`SUPERUSER`/`ADMIN`/`EVERYONE` 等），组合权限自动生成组合标签（如 `(SUPERUSER & PRIVATE)`），未标注的自定义权限经 `describe_permission()` 返回 `CUSTOM`；Web 表格将英文标识映射为中文（超级管理员/管理员/所有人/自定义等）。

**禁用单条命令：**

点击「禁用」按钮，该命令不再参与调度，但插件其余功能不受影响。相当于在不卸载插件的前提下关闭某个命令。

**调整优先级：**

直接修改表格中的优先级数字，回车生效。优先级越小越先执行，范围为 0–100。

**API 端点：**

| 方法  | 路径                               | 说明                               |
| --- | -------------------------------- | -------------------------------- |
| GET | `/api/command/conflicts`         | 列出所有命令及冲突信息（含 `permission` 权限等级） |
| PUT | `/api/command/{owner}/{command}` | 更新命令状态（`disabled` / `priority`）  |
