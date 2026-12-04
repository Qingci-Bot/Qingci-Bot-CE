# 插件开发指南

> 独立插件开发推荐使用零依赖 SDK：[Plugins-SDK](https://github.com/Qingci-Bot/Plugins-SDK)（`qingci-plugin-sdk`），无需克隆主项目即可开发插件。

## 专题导航

| 文档 | 内容 |
| --- | --- |
| 本文档 | 命名规范、目录结构、`PluginBase`、`PluginStatus`、注入依赖、`plugin.json`、加载方式与注意事项 |
| [匹配器、规则与多平台](./matchers-and-rules.md) | `Matcher` / `Rule` / `Permission`、子指令、类型化消息段、会话阶梯与 5 个完整示例 |
| [生命周期、依赖注入与协作](./lifecycle-and-di.md) | DI 容器、`Depends`、数据目录、第三方依赖、钩子、`EventBus`、`require`/`export` 与中间件 |
| [进阶能力与扩展](./advanced.md) | `@llm_tool`、配置表单 Schema、热重载、i18n、`SessionState`、Web 页面/API 与常用接口 |
| [插件测试（TestBot）](./testing.md) | 基于 `bot.testing` 的轻量测试沙箱与事件工厂 |

## 命名规范

| 项目        | 规范                                            | 示例                         |
| --------- | --------------------------------------------- | -------------------------- |
| 目录名       | 小写英文 + 下划线，与 `name` 一致，**不能以** **`_`** **开头** | `chat/`、`my_plugin/`       |
| 入口文件      | 目录下的 `__init__.py`                            | `chat/__init__.py`         |
| 类名        | `{Name}Plugin` 帕斯卡命名                          | `ChatPlugin`、`HelloPlugin` |
| `name` 属性 | 小写英文 + 下划线，插件唯一标识，**必填**                      | `"chat"`、`"my_plugin"`     |

**硬性约束：**

- 目录名以 `_` 开头（如 `_template/`）会被跳过，不会加载

- 每个插件包只能定义 **1 个** `PluginBase` 子类，多个会报错

- 插件类必须定义在 `__init__.py` 模块内，不能从其他模块 `import` 进来

- `name` 与其他已加载插件重名时**警告并覆盖**（后加载者胜出，仅记录 warning 不报错）

- 单文件 `.py` 插件仍兼容，但推荐使用目录结构

## 目录结构要求

框架通过扫描 `plugins/` 目录识别插件。**目录型插件**（推荐）和**文件型插件**（兼容）的判断规则：

| 形态  | 识别条件                                    | 入口                                 |
| --- | --------------------------------------- | ---------------------------------- |
| 目录型 | 目录内存在 `__init__.py` **或** `plugin.json` | `__init__.py`（必须含 `PluginBase` 子类） |
| 文件型 | `plugins/<name>.py`                     | 文件本身                               |

**同名优先**：若 `plugins/chat/` 和 `plugins/chat.py` 同时存在，目录型优先，文件型被忽略。

**目录型插件结构：**

```
plugins/my_plugin/          # 目录名 = 插件名（不能以 _ 或 . 开头）
├── __init__.py              # 必需：插件入口，含 PluginBase 子类
├── plugin.json              # 可选：元数据（用于元数据发现与依赖声明；不合并类属性）
├── requirements.txt         # 可选：Python 第三方依赖声明（见「插件第三方依赖」）
├── utils.py                 # 可选：插件内部模块
└── web/                     # 可选：Web 管理页面静态文件
    ├── index.html           # 入口页面（register_page 自动加载）
    ├── style.css
    └── app.js
```

**硬性要求：**

- 目录名不能以 `_` 或 `.` 开头，否则跳过加载

- `__init__.py` 必须存在，且其中定义**恰好 1 个** `PluginBase` 子类

- 插件类必须直接定义在 `__init__.py` 中，不能从子模块 `import` 导入

- 若 `__init__.py` 不存在但 `plugin.json` 存在，目录被识别为插件但加载会失败（缺少入口）

- 其他 `.py` 文件（如 `utils.py`）可自由存放，不会被解析为独立插件

***

Qingci-Bot CE 插件系统借鉴 NoneBot2 的 Matcher/Rule/Permission 设计，支持两种开发方式：

- **新式（推荐）**：用 `on_command`/`on_message` 等装饰器注册 Matcher，配合 Rule 规则匹配和 Permission 权限控制

- **旧式（兼容）**：重写 `on_message` 方法，返回回复文本

两种方式可共存，Dispatcher 按 priority 优先调度 Matcher，无匹配时回退到旧式 `on_message`。

## 两种插件形态（内置 vs 独立 SDK）

插件协议层（`PluginBase`/`Matcher`/`Permission`/`Rule`/`MessageContext`）统一由独立插件 SDK 维护：`bot/plugin/protocol/*.py` 为薄转发，`bot/plugin/{base,matcher,permission,rule,ratelimit,session,events}.py` 为兼容再导出。两种插件形态的基类是**同一个类**，只是导入入口不同：

| 形态           | 基类导入                                       | 适用场景                    |
| ------------ | ------------------------------------------ | ----------------------- |
| 内置式          | `from bot.plugin.base import PluginBase`   | 与主项目同仓库开发的插件（底层即转发 SDK） |
| 独立 SDK 式（推荐） | `from qingci_plugin_sdk import PluginBase` | 独立工作区开发、可分发/版本化的插件      |

SDK 式插件在 [Plugins-SDK](https://github.com/Qingci-Bot/Plugins-SDK) 工作区开发（SDK 已随 exe 打包，插件运行时无需另行安装），两类插件混用不受影响：`PluginManager` 自动识别 SDK 式 `PluginBase` 子类，并调用 `set_data_root()` 将数据目录重定向到当前实例（`data_root()/plugins/<name>/`），保持实例隔离。由于内置插件的 `bot.plugin.base` 也是 SDK 转发，内置插件同样经此路径，实例隔离行为一致。

## 插件基类

所有插件继承 `PluginBase`（可从 `bot.plugin.base` 或 `qingci_plugin_sdk` 导入，两者等价）：

```python
from bot.plugin.base import PluginBase, PluginStatus
# 或
# from qingci_plugin_sdk import PluginBase, PluginStatus


class MyPlugin(PluginBase):
    # 插件元信息（必填 name，其余可选）
    name = "my_plugin"
    version = "1.0.0"
    author = "YourName"
    description = "插件描述"
    category = "tool"  # 插件分类：chat / admin / tool / fun / 自定义
    require = []  # 依赖的其他插件 name 列表，支持 PEP 440 版本约束（如 "chat>=1.0,<2.0"）

    async def on_load(self):
        """插件加载时调用（必须实现）"""
        # 新式：在这里注册 Matcher
        # 旧式：可做初始化
        ...

    async def on_unload(self):
        """插件卸载时调用（必须实现）"""
        ...

    async def on_disable(self):
        """插件被禁用时调用（可选，用于停用定时任务等轻量清理）"""
        pass

    async def on_enable(self):
        """插件被启用时调用（可选，用于恢复定时任务等）"""
        pass

    # 旧式消息处理（已弃用；新插件请用 Matcher，见「示例五」）
    async def on_message(self, ctx: MessageContext) -> str | None:
        return None
```

## 插件状态（PluginStatus）

插件状态由 `PluginStatus` 枚举管理，替代原 `enabled` 布尔值：

| 状态          | 值             | 说明                   |
| ----------- | ------------- | -------------------- |
| `LOADING`   | `"loading"`   | 正在加载（on\_load 执行中）   |
| `LOADED`    | `"loaded"`    | 已加载，正常运行             |
| `DISABLED`  | `"disabled"`  | 已禁用，跳过事件分发           |
| `ERROR`     | `"error"`     | 加载/运行出错              |
| `UNLOADING` | `"unloading"` | 正在卸载（on\_unload 执行中） |

```python
# 状态属性（只读）
plugin.status  # PluginStatus.LOADED
plugin.enabled  # bool，向后兼容：LOADING/LOADED 为 True
```

## 注入的依赖

插件加载后，以下属性由 `PluginManager` 自动注入：

| 属性                     | 类型                    | 说明                             |
| ---------------------- | --------------------- | ------------------------------ |
| `self.bot`             | `QingciBot`           | Bot 主实例                        |
| `self.db`              | `Database`            | SQLite 数据库（基于 SQLModel）        |
| `self.config`          | `ConfigManager`       | 配置管理器（可读写 `config.yaml`）       |
| `self.connection`      | `OneBotConnection`    | OneBot 连接（可调用 QQ API）          |
| `self.llm`             | `LLMManager`          | LLM 管理器（基于 litellm）            |
| `self.scheduler`       | `BotScheduler`        | 定时任务调度器                        |
| `self.tool_registry`   | `ToolRegistry`        | Function Calling 工具注册表         |
| `self.knowledge_store` | `KnowledgeStore`      | 知识库（RAG 未启用时为 None）            |
| `self.session_state`   | `SessionStateManager` | 会话状态（TTL 键值存储）                 |
| `self.event_bus`       | `EventBus`            | 跨插件事件总线（发布-订阅）                 |
| `self.matchers`        | `list[Matcher]`       | Matcher 列表（在 `on_load` 中填充）    |
| `self.i18n`            | `I18n`                | 国际化翻译器（`self._ = self.i18n.t`） |
| `self.data_dir`        | `Path`                | 插件专属数据目录（自动创建）                 |

### 平台差异（写跨平台插件必读）

事件模型是统一的（OneBot 12），但**各平台的能力与 ID 语义并不等价**。以下是接入 OneBot 之外的平台时容易踩的点：

| 维度 | OneBot 11 / 12（协议端） | Telegram | QQ 官方机器人 |
| --- | --- | --- | --- |
| `ctx.user_id` / `ctx.group_id` | 真实 QQ 号 / 群号（整数） | Telegram 数字 ID | **由 openid 稳定哈希得到的整数**，不是 QQ 号 |
| 群聊触发 | 按 `bot.trigger_mode`（默认需 @） | 需 @Bot（或给管理员权限） | **天然只在 @机器人 时收到消息**，正文已去掉 @ 前缀 |
| 群管 API | 完整（踢人/禁言/名片等） | 无 | **无**（`call_api` 对群管动作抛 `NotImplementedError`） |
| 主动发消息 | 任意会话 | 需已有 chat_id | 仅能回复**来过消息**的会话，且受被动回复窗口限制（群 5 分钟/5 条，单聊 60 分钟/4 条） |
| 消息 ID | 整数 | 整数 | 字符串（`ROBOT1.0_...`），`reply` 段可用 |
| 重复推送 | 少见 | 无 | 常见，适配器已按消息 ID 去重 |

实践建议：

- **不要假设 ID 可读或可枚举**。QQ 官方机器人拿不到 QQ 号，`ctx.user_id` 是哈希值；要持久化用户标识就用 `ctx.user_id`（同一用户稳定），需要与开放平台对齐时读 `ctx.sender["openid"]`。
- **不要假定群管能力存在**。调用前判断 `self.bot.platforms[ctx.platform].supports_request_approval` 等能力位，或捕获 `NotImplementedError` 给出友好提示。
- **主动推送不要写死在业务逻辑里**。QQ 侧被动回复窗口过期后可能直接失败，应捕获 `QQPassiveWindowError`（`bot.core.platforms.qq`）并向用户提示"再发一条消息"。
- 平台特有事件（Telegram 的 `message_edited` / `callback_query`，QQ 的群机器人增删等）都以扩展 `notice` / meta 事件上报，用 `on_notice()` 消费即可，不会污染消息链路。

## 插件元数据发现（plugin.json）

在插件目录下放置 `plugin.json` 文件，无需导入模块即可发现插件元信息：

```json
{
  "name": "my_plugin",
  "version": "1.0.0",
  "author": "YourName",
  "description": "插件描述",
  "category": "tool"
}
```

> 注意：`plugin.json` 仅承载元数据发现与依赖声明（`requirements` 字段，声明 Python 包依赖）；插件元信息（`name`/`version`/`require` 等）仍以类属性为准，不会从 `plugin.json` 合并。

框架提供 `GET /api/plugin/discover/metadata` API 扫描插件目录根层 `.py` 文件旁的同名 `plugin.json`（文件型插件），无需导入模块即可发现元信息。

## 插件加载方式

**方式一：外部目录自动加载（推荐）**

将插件包（目录）放入**当前实例的插件目录** `instances/<name>/plugins/` 中，Bot 启动时自动扫描加载（源码运行时默认 `app_root()/plugins`，实例模式下自动指向实例内 `plugins/`；`plugins_dir()` 可查询当前位置）。无需手动操作，源码运行和 exe 打包均支持。

```
instances/<name>/plugins/
├── __init__.py        # 包标记（自动创建）
├── _template/         # 完整模板（以 _ 开头，不会被加载）
│   ├── __init__.py
│   └── plugin.json
├── hello/             # 最小示例
│   └── __init__.py
└── my_plugin/         # 你的插件 → 自动加载
    ├── __init__.py    # 插件入口（必需）
    ├── plugin.json    # 元数据（可选）
    └── web/           # Web 管理页面（可选）
        └── index.html
```

> 以 `_` 开头的目录（如 `_template/`）不会被自动加载，可放心保留模板。
> 单文件 `.py` 插件仍兼容，但同名时目录型优先于文件型。

**方式二：Web UI 加载**

在「插件管理」页面输入模块路径（如 `plugins.my_plugin`），点击加载。

**方式三：内置插件**

将插件文件放入 `bot/plugin/builtin/` 目录，Bot 启动时自动加载。

**方式四：在线安装（install）**

通过代码调用 `PluginManager.install(bot, source)` 可从远程/本地来源安装插件到 `plugins/` 目录并自动加载：

```python
# 支持：git 仓库、HTTP 归档 URL
ok = await bot.plugin_manager.install(
    bot, "https://github.com/user/my_plugin/archive/refs/heads/main.zip"
)
ok = await bot.plugin_manager.install(
    bot, "git+https://github.com/user/my_plugin.git", name="my_plugin"
)
# 本地目录/归档需显式 allow_local=True（默认拒绝，防止远端来源触达本地路径）
ok = await bot.plugin_manager.install(bot, "/path/to/local/plugin", allow_local=True)
```

安装流程：拉取到 `plugins/<name>/` → 自动安装 `requirements.txt`（或 `plugin.json` 的 `requirements` 字段）声明的 Python 依赖到实例隔离的 `data_root()/deps/<name>/` 目录 → 加载插件。来源支持 git 仓库、HTTP 指向 zip/tar 的归档、本地目录或归档文件。

## 注意事项

- `on_load` 和 `on_unload` 是 `@abstractmethod`，**必须实现**（可以是 `pass`）

- `on_disable` 和 `on_enable` 是可选钩子：禁用/启用不触发 `on_load`/`on_unload`，仅做轻量清理（如停用/恢复定时任务）

- 插件被禁用后，实例保留在内存中，Matcher 和旧式回调均不触发，API 返回的 `enabled` 字段反映当前状态

- 插件中不要使用阻塞操作（如 `time.sleep`），用 `asyncio.sleep` 代替

- Matcher handler 返回空字符串 `""` 也会被当作回复发送（判空为 `is not None`）；旧式 `on_message` 返回空字符串不会发送，不需要回复时返回 `None`

- 插件可通过 `self.config` 修改配置，但需调用 `self.config.save()` 持久化

- 热重载会重新执行模块代码，类级别的可变状态会丢失

- 模块级装饰器注册的 Matcher 会自动关联到同模块的 PluginBase 子类

- 插件重载采用"先建后拆"：新版本加载成功前旧插件保持生效；新版本加载失败时旧插件继续工作，不会出现插件真空

- 重载后的模块若不再定义插件类，重载接口会返回失败（而非静默成功），旧插件保持生效

***
