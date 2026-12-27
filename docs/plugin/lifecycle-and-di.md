# 生命周期、依赖注入与跨插件协作

> 返回 [插件开发总览](./README.md) · 上一篇：[匹配器、规则与多平台](./matchers-and-rules.md) · 下一篇：[进阶能力与扩展](./advanced.md)

## 依赖注入容器（DI Container）

框架内置轻量级 DI 容器 `bot.core.di`，按类型自动注入服务。插件只需声明类型注解即可：

```python
from bot.core.session_state import SessionStateManager


class MyPlugin(PluginBase):
    name = "my_plugin"
    # 声明类型注解后，框架自动注入
    session_state: SessionStateManager
    # 也支持 Optional 类型（PEP 604：X | None）
    # db: Database | None = None
    # llm: LLMManager | None = None
```

`PluginManager._init_plugin` 会先调用 `await bot.di.inject(plugin)` 按类型自动注入，再手动赋值兜底保证兼容。

**注入特性：**

- 支持 `Optional[X]` / `X | None` 类型注解（自动提取内部类型）

- 不会覆盖已设置的非 None 属性值

- 支持 `register_as(InterfaceType, instance)` 接口绑定

**生命周期：**

| 生命周期        | 说明               |
| ----------- | ---------------- |
| `SINGLETON` | 全局唯一实例（默认）       |
| `TRANSIENT` | 每次 resolve 创建新实例 |
| `SCOPED`    | 同一 scope 内返回同一实例 |

## handler 参数级依赖注入（Depends）

Matcher handler 的**参数**也支持依赖注入：框架按函数签名自动解析参数，将 `MatcherContext`、`Bot` 实例及 DI 容器中的服务注入到调用位置，无需手动从 `ctx` 或 `self` 取。

```python
from bot.core.di import Depends
from bot.core.session_state import SessionStateManager
from bot.plugin.matcher import MatcherContext, on_command


@on_command("stats")
async def stats(
    ctx: MatcherContext,  # 混合上下文（自动注入）
    state: SessionStateManager = Depends(SessionStateManager),  # Depends 显式声明
    bot: QingciBot = None,  # 类型注解自动解析
): ...
```

**参数解析规则（按顺序）：**

1. 注解为 `MatcherContext` 类型，或参数名为 `ctx`/`match` → 注入匹配上下文
2. 默认值为 `Depends(...)` → 按其依赖解析（支持类型 / 可调用依赖）
3. 注解为 `Bot` 类型 → 注入 `bot` 实例
4. 注解可在 DI 容器解析 → 从容器注入
5. 其余带默认值参数 → 使用默认值
6. 其余参数 → 视为上下文（向后兼容）

`Depends` 接受 `use_cache=True` 参数（当前保留兼容、暂未实现缓存）；可调用依赖的返回值会自动等待 `await`。

## 插件数据目录（data\_dir）

每个插件拥有专属数据目录 `data_root()/plugins/<name>/`（默认 `app_root()/data/plugins/<name>/`；实例模式下为 `instances/<name>/data/plugins/<name>/`），用于持久化运行时数据（缓存、导出文件等）。目录自动创建；**卸载插件（默认）不删除数据目录**（保留以防重装），仅「彻底删除（purge=true）」时才一并删除数据目录与第三方依赖。

```python
async def on_load(self):
    # 写入持久化数据
    (self.data_dir / "cache.json").write_text('{"key": "value"}', encoding="utf-8")
```

## 插件第三方依赖

插件可声明自己的 Python 第三方库依赖（随插件分发，不随 exe 打包）。在插件目录放置 `requirements.txt`，或在 `plugin.json` 中声明 `requirements` 字段：

```json
// plugin.json 也可声明
{"name": "my_plugin", "requirements": ["httpx>=0.27", "jieba"]}
```

加载时 `PluginManager` 自动把依赖安装到**当前实例隔离 + 每插件独立**的依赖目录（`data_root()/deps/<插件名>/`，实例模式下为 `instances/<name>/data/deps/<插件名>/`），并把该插件自己的依赖目录注入 `sys.path`，插件可直接 `import` 其声明的依赖，不污染主程序环境：

```python
# plugins/my_plugin/__init__.py
import httpx  # requirements.txt 声明后可直接使用


class MyPlugin(PluginBase):
    name = "my_plugin"
```

> **注意**：依赖按插件隔离在 `deps/<插件名>/` 子目录（非共享平铺），因此不同插件声明**同一包的不同版本**互不影响，也不会遮蔽框架内置包（某插件声明的包只对该插件可见）。卸载插件（默认）不删除其依赖目录（与插件数据目录一致，保留以防重装）；「彻底删除（`DELETE /api/plugin/{name}?purge=true`）」会一并清理 `deps/<插件名>/`、安装标记并从 `sys.path` 移除注入项。

**依赖安装规则：**

- 声明内容未变化时跳过安装（按内容哈希幂等），`requirements.txt` 变更才触发重装

- 安装器：源码与 exe 打包版均优先 `uv pip install --target`（打包版用随产物的 uv.exe，经 `sys._MEIPASS` 定位），无 uv 时回退 `python -m pip`（打包版为内嵌 pip）

- 安装失败仅记录警告，不阻止插件加载（插件缺依赖 import 时会报 `ModuleNotFoundError`）

**安全开关：** 自动安装由 `config.yaml` 的 `bot.auto_install_plugin_deps` 控制（默认 `true`）。关闭后插件 `requirements.txt` 不再触发任何包安装（降低供给链风险），但依赖缺失时插件会加载失败：

```yaml
# config.yaml
bot:
  auto_install_plugin_deps: false
```

## 全局生命周期钩子

插件可覆写以下钩子，在 Bot 与连接的关键节点获得通知（全部为可选，异常隔离，不影响主流程）：

| 钩子                    | 触发时机                               | 说明                     |
| --------------------- | ---------------------------------- | ---------------------- |
| `on_startup()`        | Bot 启动完成、所有插件加载完毕后                 | 连接数据库、注册后台任务等耗时初始化     |
| `on_shutdown()`       | Bot 停止时（在 `on_unload` 之前）          | 释放 `on_startup` 中申请的资源 |
| `on_bot_connect()`    | 有 OneBot 11 会话（协议端）连接到反向 WebSocket | 初始连接与重连均触发，用于初始化会话资源   |
| `on_metaevent(event)` | 元事件到达（heartbeat / lifecycle 等）     | 旁路通知，每个插件都会收到；返回值被忽略 |
| `on_disable()`        | 插件被禁用时（`disable()`）               | 暂停插件内部状态、注销手动注册的 LLM 工具 |
| `on_enable()`         | 插件从禁用态恢复时（`enable()`）            | 恢复插件内部状态、重新绑定 LLM 工具  |
| `on_config_update()`  | 插件或全局配置热更新后                        | 同步最新配置到运行态，无需重启 Bot    |
| `get_status_summary()` | `/status`、`/api/bot/status`、Prometheus 采集时 | **零 DB 查询**的轻量内存摘要（同步方法，返回 `dict`），供可观测与能力提示词复用 |

```python
class MyPlugin(PluginBase):
    name = "my_plugin"

    async def on_startup(self):
        # 连接建立后台任务、预热缓存等
        pass

    async def on_bot_connect(self):
        # 协议端连接上时向管理员打招呼
        pass

    async def on_shutdown(self):
        # 释放 on_startup 申请的资源
        pass
```

## 事件总线（EventBus / 跨插件事件广播）

事件总线提供发布-订阅式跨插件事件广播，让插件间**无需显式依赖**即可协作（区别于 `export`/`require` 的服务式调用）。插件通过注入的 `self.event_bus` 使用：

```python
# 订阅方：关注某事件的插件
class MyPlugin(PluginBase):
    name = "my_plugin"

    async def on_load(self):
        await self.event_bus.subscribe("order.created", self._on_order_created)

    async def _on_order_created(self, event_type: str, data: dict) -> None:
        # 收到其他插件发布的事件
        order_id = data.get("order_id")
        ...


# 发布方：在 handler 中发布事件
@on_command("order")
async def order(ctx: MatcherContext) -> str:
    await ctx.plugin.event_bus.publish("order.created", order_id=123, amount=99)
    return "订单已创建"
```

**API 速查：**

| 方法                                                     | 说明                                                                   |
| ------------------------------------------------------ | -------------------------------------------------------------------- |
| `await subscribe(event_type, handler, *, owner=None)`  | 订阅事件；传 `owner=self.name` 后插件卸载时自动批量退订（支持 async / sync handler） |
| `await unsubscribe(event_type, handler)`               | 取消单个订阅                                                               |
| `unsubscribe_by_owner(owner)`                          | 批量退订指定 `owner` 的全部事件订阅（`PluginManager.unload()` 自动调用）          |
| `await publish(event_type, **data)`                    | 发布事件，异步通知所有订阅者（异常隔离，单个订阅者异常不影响其他）                                   |
| `subscribe_sync(event_type, handler, *, owner=None)`   | 同步订阅（非 async 上下文使用，同样支持 `owner`）                                     |
| `has_subscribers(event_type)`                          | 是否有订阅者                                                               |
| `await clear()`                                        | 清空所有订阅                                                               |

- 订阅 `"*"` 接收所有事件（通配）

- 事件 `data` 为 dict，`publish` 的关键字参数即为其内容

- 事件总线已注入 DI 容器（`EventBus` 类型），handler 参数级 DI 中可按 `Depends(EventBus)` 或类型注解获取

- **推荐**：订阅时统一传 `owner=self.name`，插件卸载时框架自动通过 `unsubscribe_by_owner()` 回收全部订阅，避免热重载后遗留幽灵回调

- **框架与内置插件标准事件**：`group.config_changed`（群配置变更，失效聊天缓存）、`rag.reloaded`（知识库热重建）、`memory.*`、`knowledge.*`、`reminder.*`、`imagegen.*`、`voice.*`

## 禁用隔离与热重载安全

自 `v1.24.0` 起，框架对插件禁用态与热重载提供统一治理：

- **禁用/启用自动联动（`PluginManager.disable()` / `enable()`）**：
  - 自动暂停/恢复归属该插件的 `BotScheduler` 定时任务（建议以 `f"{self.name}@{id(self)}"` 作为实例级任务归属，避免热重载时新旧实例互相误删）
  - 自动暂撤/恢复经 `@llm_tool` 装饰器注册的工具
  - 禁用期间对该插件注册的 Web API（`/api/plugin-web/<name>/*`）统一返回 `503`
- **手动注册工具的热重载安全注销**：在 `on_load` 中通过 `registry.register(..., replace=True)` 注册的工具，卸载/禁用时应使用 `registry.unregister(name, handler=handler)`，防止误删新实例刚注册的同名工具（示例见 `plugins/_template/__init__.py`）。
- **核心运行期服务热刷新**：修改全局配置（`PUT /api/config`）时，框架自动调用 `QingciBot.reload_runtime_services()` 热重建 `knowledge_store` 与 `rate_limiter`，并通知实现 `on_config_update()` 的已加载插件。

## 细粒度事件处理钩子（run\_preprocessor / on\_calling\_api）

除事件级钩子与插件级 `before/after_handler` 外，框架提供两个更细粒度的全局钩子，用于跨插件横切逻辑：

**Matcher 运行前钩子（run\_preprocessor）：** 在 Matcher 匹配成功、handler 运行前触发，用于横切鉴权、审计、改写上下文。通过注入的 `bot` 注册：

```python
@on_command("admin")
async def admin(ctx: MatcherContext) -> str:
    return "管理指令"


# 在插件 on_load 中注册（或直接调用 ctx.bot.add_matcher_preprocessor）
async def check_admin(bot, matcher, mctx) -> str | None:
    if not is_admin(mctx.user_id):
        return "无权限执行此指令"  # 返回非 None 即拦截该 Matcher
    return None  # 返回 None 则放行


bot.add_matcher_preprocessor(check_admin)  # 此处的 bot 为注入的 Bot 实例
```

- 钩子签名 `async (bot, matcher, mctx) -> str | None`（也支持 sync）；返回非 None 作为拦截回复并停止整个分发链

- 仅在规则/权限匹配成功后触发；未命中任何 Matcher 的事件不触发

- 单个钩子异常隔离（记录后继续下一个），不影响主链路

- 与事件级 `register_pre_hook`（事件级别、调度前）和插件级 `register_before`（插件内、handler 前）三级钩子互补

**平台接口调用钩子（on\_calling\_api）：** 每次 Bot 调用 OneBot API 前触发，用于横切鉴权、参数改写、审计。通过 `bot.register_api_hook(fn)`（或 `connection.on_api_call(fn)`）注册：

```python
bot.register_api_hook(check_api)


async def check_api(api_name: str, params: dict) -> dict | None:
    if api_name == "send_group_msg":
        params["message"] = f"[审计] {params['message']}"  # 改写参数
        return params
    if api_name == "set_group_ban":
        raise PermissionError("禁止执行禁言")  # 抛异常阻止调用
    return None  # 保持原样
```

- 钩子签名 `async (api_name, params) -> dict | None`；返回新 params 替换原参数，返回 None 保持原样，抛异常则阻止该次 API 调用

- 覆盖所有经 `OneBotConnection.call_api` 的调用（含 `send_*`/`get_*` 便捷方法）

## 插件依赖（require）

插件可声明依赖的其他插件，加载前 `PluginManager` 会自动先加载依赖：

```python
from bot.plugin.base import PluginBase


class MyPlugin(PluginBase):
    name = "my_plugin"
    require = ["admin"]  # 依赖 admin 插件（内置插件名或已加载插件名）

    async def on_load(self):
        # 通过 bot 获取依赖插件实例，调用其公开方法
        admin = self.bot.plugin_manager.get("admin")
        ...
```

- 依赖已注册则跳过；未注册时尝试加载 `bot.plugin.builtin.<name>` 模块

- 依赖缺失或形成循环依赖时插件加载失败（报错并保持旧插件生效）

**PEP 440 版本约束：**

```python
require = ["chat>=1.0,<2.0"]  # 依赖 chat 插件 1.x 版本
require = ["admin>=1.1"]  # 依赖 admin 插件 1.1 及以上
require = ["knowledge"]  # 无版本约束
```

## 插件级配置（plugin\_config）

插件可通过定义 `Config` 内嵌类声明配置项，框架自动从 `config.yaml` 的 `plugins.<name>` 节加载：

```python
from pydantic import BaseModel


class MyPlugin(PluginBase):
    name = "my_plugin"

    class Config(BaseModel):
        greeting: str = "你好"
        max_length: int = 100

    async def on_load(self):
        # self.plugin_config 已自动加载，类型为 Config 实例
        greeting = self.plugin_config.greeting
        ...
```

`config.yaml` 对应配置：

```yaml
plugins:
  my_plugin:
    greeting: "Hello"
    max_length: 200
```

## 插件导出/导入（export / require）

插件间可通过 `export()` / `get_exports()` 暴露和调用服务接口：

```python
# 提供方（chat 插件）
class ChatPlugin(PluginBase):
    name = "chat"

    async def on_load(self):
        self.export("get_history", self.get_history)
        self.export("clear_history", self.clear_history)


# 消费方（依赖 chat 插件）
class MyPlugin(PluginBase):
    name = "my_plugin"
    require = ["chat"]

    async def on_load(self):
        chat = self.get_exports("chat")  # 获取导出字典
        history = await chat["get_history"](user_id=123)
```

> 注意：获取导出使用 `get_exports()` 方法，`require` 仅作为类属性声明依赖（两者原本重名，已拆分）。

## 插件级中间件（register\_before / register\_after）

每个插件可注册 handler 前置/后置钩子，拦截或修改 handler 返回值：

```python
class MyPlugin(PluginBase):
    name = "my_plugin"

    async def on_load(self):
        # 前置钩子：返回非 None 时拦截，跳过 handler
        self.register_before(self._before_handler)
        # 后置钩子：可修改 handler 返回值
        self.register_after(self._after_handler)

    async def _before_handler(self, matcher, ctx):
        # 记录日志、限流检查等
        return None  # None 表示不拦截

    async def _after_handler(self, matcher, ctx, result):
        # 追加签名、脱敏过滤等
        return result
```

## 全局事件钩子（消息中间件）

Bot 提供全局前置 / 后置钩子，用于横切统计、审计、预处理，建议在插件 `on_load` 中注册：

```python
# 前置钩子：async (event, ctx) -> str | None
# 返回非 None 时拦截该事件，返回值作为回复发送并终止分发
async def pre_hook(event, ctx):
    return None


# 后置钩子：async (event, ctx, reply) -> None
# 在消息回复发送后触发（reply 为最终回复或 None）
async def post_hook(event, ctx, reply):
    pass


self.bot.register_pre_hook(pre_hook)
self.bot.register_post_hook(post_hook)
```

钩子异常隔离（不影响主链路），注册自动去重。
