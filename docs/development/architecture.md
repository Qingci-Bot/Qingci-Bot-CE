# Qingci-Bot CE 架构

## 系统架构

```
┌──────────┐  OneBot 11 WS  ┌──────────────────────────────────────────┐   HTTP/WS   ┌──────────┐
│  OneBot  │ ◄────────────► │            Qingci-Bot CE                │ ◄─────────► │  Web UI  │
│(OneBot 11)│  收发消息/事件  │  ┌──────────────────────────────────┐   │   API 推送   │  (管理端)  │
└──────────┘                 │  │ aiocqhttp (反向 WS 服务端)        │   │            └──────────┘
                             │  ├──────────────────────────────────┤   │
                             │  │ v11_compat (v11 事件 → v12 翻译) │   │
                             │  ├──────────────────────────────────┤   │
                             │  │ Telegram (长轮询 → OneBot 12 事件)│   │
                             │  ├──────────────────────────────────┤   │
                             │  │ Dispatcher (OneBot 12 事件模型)   │   │
                             │  ├──────────────────────────────────┤   │
                             │  │ PluginManager (热加载/双轨调度)    │   │
                             │  ├──────────────────────────────────┤   │
                             │  │ LLMManager (litellm 多提供商)     │   │
                             │  ├──────────────────────────────────┤   │
                             │  │ Database (SQLModel + Alembic)    │   │
                             │  └──────────────────────────────────┘   │
                             └──────────────────────────────────────────┘
```

### 数据流

1. **OneBot 11 协议端**（如 LLBot / NapCat / go-cqhttp）通过 OneBot 11 反向 WebSocket 连接至 Qingci-Bot CE；**OneBot 12 协议端**（NapCat / Lagrange.OneBot）走独立端口的原生反向 WebSocket；**Telegram** 由 `telegram.py` 以 Bot API 长轮询接入；**QQ 官方机器人**由 `qq.py` 连 QQ 开放平台的 WebSocket 网关
2. **aiocqhttp** 收到 OneBot 11 事件，经 **v11\_compat**（`bot/core/v11_compat.py`）翻译为 **OneBot 12** 事件（`type`/`detail_type`/`message[]`）；**telegram / onebot12 / qq 适配器**直接将各自原生事件归一化为 OneBot 12 事件（注入 `platform` 字段），统一分发至 **Dispatcher**
3. **Dispatcher** 以 OneBot 12 事件模型解析出 `MessageContext`（`Message.from_raw` 自动归一化 v11/v12 消息段），按 priority 调度 **PluginManager** 中的 Matcher，匹配 Rule/Permission 后执行 handler
4. 未匹配则回退到旧式 `on_message`；内置 chat 插件调用 **LLMManager** 生成回复
5. 回复按 **MessageContext.platform** 路由到对应 **PlatformAdapter**，最终发送回 OneBot 协议端（QQ 用户）、Telegram 对话或 QQ 官方机器人（群 / 单聊 openid）；发送层消费 OneBot 12 标准消息段（`send_message` 动作的 `message` 参数），由各适配器映射为平台私有格式
6. **Web UI** 通过 HTTP/WebSocket 与 API 服务通信，管理配置、插件、日志等（侧边栏展示各平台实时连接状态）

> **多平台原则**：事件在入口归一化为 OneBot 12、回复在出口路由回平台，插件/命令对来源平台完全无感知——一套 Matcher/Rule/Permission 逻辑基于统一事件模型天然支持所有已接入平台。

> **事件契约层**：`bot/core/events.py` 定义 `V12Event` / `V11Event` TypedDict 契约与只读 `EventView`，Dispatcher 的字段默认值统一在此维护。事件在运行时**仍是同一个 dict** —— `MessageContext.from_v12_event` 及插件的 `Permission.check` / `Rule.check` 都由 SDK 以 dict 定义，换成自定义对象会让内置插件与外部插件走两条路径。`PlatformAdapter.emit_event()` 在边界做**非阻断**结构检查（只要求 `type` / `detail_type`），缺字段只记 WARNING 并原样转发；完整校验留给契约测试与新增适配器自检。

> **配置契约**：`config.example.yaml` 的顶层节必须与 `AppConfig` 的字段一一对应，由 `tests/test_config_example_contract.py` 锁定（Pydantic 默认忽略未知键，写错字段名会被静默吞掉，因此必须显式检查）。示例保留手写注释、不做生成替换；新增配置字段时同步补示例，测试会拦住漂移。

### 协议层归属

插件系统的协议层（`PluginBase` / `Matcher` / `MatcherContext` / `Permission` / `Rule` / `MessageContext` / `RateLimiter`）**统一由独立插件 SDK 维护**（[Plugins-SDK](https://github.com/Qingci-Bot/Plugins-SDK) 的 `qingci_plugin_sdk` 包）。主项目的 `bot/plugin/protocol/{base,context,matcher,permission,rule,ratelimit,session,events}.py` 均为薄转发（`from qingci_plugin_sdk.* import *`），`bot/plugin/` 顶层同名模块为兼容再导出，不保存任何协议层实现，从根本上消除两处定义漂移：

- 内置插件与外部插件使用**同一个**基类与匹配器体系，行为完全一致

- 修改权限语义、匹配规则等协议时只改 SDK 一处，主项目无需同步

- SDK 是主项目的**正式依赖**（`pyproject.toml` 里声明官方 PyPI 的版本区间 `qingci-plugin-sdk>=1.15.2,<2.0.0`，与 `bot/plugin/abi.py` 的 `SDK_ABI_RANGE` 一致并由契约测试锁定；`uv.lock` 记录解析版本 + wheel URL + SHA256；无需令牌或额外索引；本地开发需改 SDK 源码时 `uv pip install -e ../Plugins-SDK` 覆盖）

## 进程模型与外壳边界（无头内核库化方向）

Qingci-Bot-CE 采用**单进程 = 单 Bot 实例**（`set_bot` 重复注册有告警防护）。`main.py` 为统一入口，同一进程内承载 Bot 内核 + FastAPI/WebUI + 桌面后端：

- **CLI（默认）**：`python main.py` — Bot + API 同事件循环（`run_bot_and_api`）

- **API-only**：`python main.py --no-bot` — 仅 Web UI/API（`--api-only` 独立进程方向的雏形）

- **桌面（Electron 壳）**：Electron 桌面壳 spawn `python main.py --backend` — Python 仅作为内嵌后端（Bot+API），窗口/托盘/单实例/启动画面全由 Electron 承担；壳就绪时解析标准输出的 `\x1eQINGCI_READY <port>\x1e` 加载 Web UI

内核边界约束：

- `bot/` 内核**不反向依赖** `desktop/`（0 引用）；桌面通过 `main.run_bot_and_api` 复用同一启动序列

- 唯一例外：`bot/plugin/manager.py` 与 `bot/plugin/webapi.py` 引用 `api.auth`（插件 Web 页面 / API 的鉴权）。`api/auth.py` 是纯函数模块（不持有 FastAPI 应用实例），该引用仅用于鉴权判断，不构成进程模型耦合；内核库化时可将鉴权抽象为回调注入解除

- 无头方向：`bot/` 可独立为库（不启用桌面、未装 `[render]` 时渲染能力自动降级），CLI / API / 桌面三外壳复用同一内核装配（`composition.assemble_bot`）

数据保留：`config.log.retention_days`（默认 0 不清理）由 Bot 每日清理 `messages` / `sessions` / `usage_logs` / `audit_logs` 中超期记录（`bot/core/bot.py` `_data_retention_loop`），防止长期运行单表无限膨胀。

**全局状态边界（P1 AppScope）**：进程级服务引用统一由 `bot/core/scope.py` 的 `AppScope` 持有 —— Bot 的 DI 容器、DB 引擎与会话工厂、延迟导入的 litellm、运行日志 Handler。各模块只保留原有入口函数（`get_bot()` / `get_engine()` / `session_scope()` / `set_run_log_enabled()` 等），不再各自声明 `global`；`get_scope()` / `set_scope()` / `reset_scope()` 提供集中访问与测试隔离，且 `reset_scope()` **只清引用、不释放资源**（释放仍走 `dispose_engine()` / `_detach_runlog_handler()`）。同步原语（各类 Lock）、模块内缓存（`api/auth.py` 的 key 缓存、`api/routes/config.py` 的 fallback）、路径解析状态（`bot/paths.py`）与后台任务句柄（`api/server.py` 的 runlog pump）属于各自模块的内部状态，刻意不纳入作用域。

## 项目结构

```
Qingci-Bot-CE/
├── main.py                    # 统一入口（实例启动 / 单实例保护 / 跨进程重启）
├── pyproject.toml
├── alembic.ini                # Alembic 迁移配置
├── config.example.yaml        # 配置模板（脱敏；实例配置在 instances/<name>/config.yaml）
├── build.bat                  # PyInstaller 打包脚本（第一步：后端 onedir）
├── build-electron.bat         # Electron 打包脚本（第二步：先 build.bat 出后端 onedir，再 electron-builder 出安装版 Setup.exe + 绿色解压 zip）
├── qingci-bot-ce.spec         # PyInstaller 打包配置
├── bot/
│   ├── config.py              # 配置管理（Pydantic 模型）
│   ├── instances.py           # 实例管理（instances/<name>/ 自包含目录，含 config/plugins/data）
│   ├── paths.py               # 路径解析（app_root / data_root / plugins_dir）
│   ├── i18n.py                # 国际化翻译器（框架侧）
│   ├── alerter.py             # 错误告警器（ERROR 日志阈值 → 私聊通知管理员）
│   ├── filter.py              # 敏感词过滤器（词库 + 打码）
│   ├── broadcast.py           # 消息广播（WS 实时推送 broker）
│   ├── metrics.py             # 运行指标导出（Prometheus 文本格式，零依赖，不查库）
│   ├── logformat.py           # 结构化 JSON 日志 + 文件轮转 + 运行日志采集（RunLogHandler 环形缓冲）
│   ├── logredact.py           # 日志脱敏（API Key / token 打码）
│   ├── html_renderer.py       # HTML → 图片渲染服务（Playwright 无头 Chromium，可选依赖）
│   ├── core/
│   │   ├── bot.py             # Bot 主类（生命周期、事件调度、全局钩子）
│   │   ├── composition.py     # 组合根（assemble_bot：组件装配 + DI 注册）
│   │   ├── v11_compat.py      # OneBot 11 事件 → OneBot 12 事件翻译层（双模归一化入口）
│   │   ├── platforms/         # 多平台适配器（base.py PlatformAdapter 契约 + onebot11.py + onebot12.py + telegram.py + qq.py）
│   │   ├── connection.py      # 兼容再导出（实际实现在 platforms/onebot11.py）
│   │   ├── dispatcher.py      # 消息分发 + Matcher 调度（MessageContext 引 protocol.context）
│   │   ├── message.py         # 类型化消息构造器（Message/MessageSegment，仅 OneBot-11 平台兼容用；v12 消息段由 SDK segments 承担）
│   │   ├── scheduler.py       # 定时任务调度器
│   │   ├── tasks.py           # 后台任务管理（防 GC + 停机等待）
│   │   ├── session_state.py   # 会话状态管理（TTL 键值存储）
│   │   ├── session_persistence.py # 会话状态快照持久化（原子写 + 容错恢复）
│   │   ├── cpu_pool.py        # CPU 执行器（asyncio.to_thread 卸载同步计算，防阻塞事件循环）
│   │   ├── event_bus.py       # 跨插件事件总线（发布-订阅）
│   │   └── di.py              # 依赖注入容器（SINGLETON/TRANSIENT/SCOPED）
│   ├── llm/
│   │   ├── adapter.py         # LLM 适配器基类（支持 tools/images）
│   │   ├── litellm_adapter.py # litellm 实现（100+ 提供商）
│   │   ├── manager.py         # 会话管理 + Token 裁剪 + 摘要 + 持久化
│   │   ├── tools.py           # Function Calling 工具注册表
│   │   ├── events_tools.py    # 类型化事件缓冲 + 事件查询 LLM 工具
│   │   └── mcp.py             # MCP 服务器接入（stdio/HTTP）
│   ├── rag/
│   │   └── knowledge.py       # 知识库（keyword 关键词检索 + vector 向量检索，后者需 lancedb）
│   ├── db/
│   │   ├── database.py        # 数据库仓储（基于 SQLModel）
│   │   ├── write_buffer.py    # 消息写入缓冲（write-behind 批量提交，避免每条消息一次事务）
│   │   ├── engine.py          # 异步引擎 + 会话工厂（WAL 模式；连接池参数可经环境变量覆盖）
│   │   │                       #  QINGCI_DB_POOL_SIZE / QINGCI_DB_MAX_OVERFLOW
│   │   └── models.py          # SQLModel 模型定义
│   ├── testing/               # 插件测试工具（TestBot + 事件构造器，无需启动真实 Bot）
│   │   ├── bot.py             # TestBot 轻量测试环境
│   │   └── events.py          # 事件构造器（v11 / v12 双模）
│   └── plugin/
│       ├── protocol/           # 插件协议层（薄转发 SDK，唯一实现来源为 Plugins-SDK）
│       │   ├── base.py         # PluginBase / PluginStatus
│       │   ├── context.py      # MessageContext
│       │   ├── matcher.py      # Matcher / MatcherContext / 工厂函数
│       │   ├── rule.py         # Rule 规则系统
│       │   ├── permission.py   # Permission 权限系统
│       │   ├── ratelimit.py    # RateLimiter 限流
│       │   ├── session.py      # Session 会话阶梯
│       │   └── events.py       # 类型化事件（notice/request）
│       ├── base.py             # 兼容再导出（指向 protocol/base.py）
│       ├── manager.py          # 插件管理器（热加载 + 模块级收集 + SDK data_root 重定向）
│       ├── installer.py        # 插件安装/卸载（来源拉取 + 归档安全解压 + 目录原子落位）
│       ├── market.py           # 插件市场：索引拉取/缓存 + 安装/更新编排
│       ├── deps.py             # 插件第三方依赖自动安装（data_root()/deps/<name>/ 按插件隔离 + sys.path 注入）
│       ├── _proc.py            # 子进程公共标志（Windows 隐藏控制台窗口）
│       ├── ssrf.py             # SSRF 防护（插件网络请求目标校验）
│       ├── matcher.py          # 兼容再导出（指向 protocol/matcher.py）
│       ├── rule.py             # 兼容再导出（指向 protocol/rule.py）
│       ├── permission.py       # 兼容再导出（指向 protocol/permission.py）
│       ├── ratelimit.py        # 兼容再导出（指向 protocol/ratelimit.py）
│       ├── session.py          # 兼容再导出（指向 protocol/session.py）
│       ├── events.py           # 兼容再导出（指向 protocol/events.py）
│       ├── webapi.py           # 插件级 Web API 适配器（register_api → /api/plugin-web/<name>/）
│       ├── llm_tool.py         # @llm_tool 插件级 LLM 工具声明（含注册到 ToolRegistry 的运行时逻辑）
│       ├── watcher.py          # 插件自动热重载监听
│       └── builtin/            # 内置插件（目录结构）
│           ├── chat/          # LLM 对话（Matcher API）
│           ├── admin/         # 管理命令（含 /filter /group）
│           ├── help/          # /help 命令（按权限列出可用命令）
│           ├── imagegen/      # AI 绘图（/image 命令）
│           ├── knowledge/     # 知识库管理（/kb 命令）
│           └── memory/        # 记忆管理（/memory 命令）：短期/长期/永久三层 +
│                              #   自主演化，并接管上下文裁剪与摘要（见 bot/llm/memory.py）
├── plugins/                   # 外部插件目录（Bot 启动时自动扫描加载；实例模式下为 instances/<name>/plugins）
│   ├── __init__.py
│   ├── _template/             # 插件开发模板（以 _ 开头，不自动加载）
│   │   ├── __init__.py
│   │   └── plugin.json        # 插件元数据模板
│   └── hello/                 # 最小示例插件
│       └── __init__.py
├── instances/                 # 实例注册表（运行时生成；每个实例一个自包含目录，无全局模式）
│   └── <name>/                # config.yaml + plugins/ + data/（DB/日志/插件数据）
├── migrations/                # Alembic 迁移脚本
│   ├── env.py                 # 异步迁移环境
│   └── versions/              # 迁移版本
├── api/
│   ├── auth.py                # API 鉴权
│   ├── audit.py               # 审计日志（埋点 + 查询）
│   ├── server.py              # FastAPI 应用（CORS / 安全响应头 / GZip 压缩 / WS）
│   └── routes/                # API 路由（bot/config/plugin/market/log/group/login/backup/command/instances/metrics）
├── web/                       # Vue 3 前端
│   └── src/
│       ├── views/             # 页面组件
│       ├── components/        # 通用组件（Drawer 等）
│       ├── stores/            # Pinia 状态管理
│       ├── router/            # 路由配置
│       └── styles/            # 全局样式
├── desktop/
│   ├── electron/              # Electron 桌面壳（Electron-Python 混合架构的壳层）
│   │   ├── src/main.js        # 主进程：解析实例→spawn Python 后端→端口发现→单实例/托盘/启动画面/生命周期
│   │   ├── src/preload.js     # 预加载桥（contextBridge，暴露最小 IPC）
│   │   └── build/             # 壳内静态资源（boot.html 启动画面 / icon.png 托盘图标）
│   ├── py/                    # Python 侧桌面辅助（无 GUI，供 CLI/headless/main 复用）
│   │   ├── single_instance.py # 进程级单实例互斥（按数据根派生命名互斥量）
│   │   └── relaunch.py        # 跨进程重启助手（CLI/headless 切换/重命名实例后重启）
│   └── assets/
│       └── app-icon.ico       # 应用图标（Python exe 图标 + Electron 窗口/exe 图标）
├── scripts/                   # 运维/构建辅助脚本
│   ├── bump_version.py        # 版本号统一升级（pyproject/bot/__init__/web/package*/desktop/electron/package*）
│   ├── verify_migrations.py   # 迁移与模型漂移校验（CI 使用）
│   ├── pack_backend.py        # 后端 onedir → 单 zip（安装包只写 1 个大文件，首启解压）
│   ├── pack_linux_server.sh   # headless 服务端 deb / rpm 打包（systemd 单元 + FHS 布局；rpm 固定 zstd-19 payload）
│   ├── smoke_install_packages.sh # 安装冒烟：把 deb/rpm 真装进目标发行版容器并断言（CI 与发版共用）
│   ├── relock_dependabot_pr.sh   # 接管 dependabot 的 pip PR（补 uv.lock，默认预览）
│   ├── license_headers.py     # 版权/SPDX 头补齐与检查（CI 由 tests/test_license_headers.py 调用）
│   └── migrate_sqlite_to_pg.py # SQLite → PostgreSQL 数据迁移
├── tests/                     # pytest 测试（按 test_<模块>.py 命名；plugin_pkg/ 为测试插件包）
│   └── plugin_pkg/            # 测试用插件（dep/di/p1/p2/sdk_llm_tool/subcmd_runtime 等）
└── data/                      # 可写数据根目录（实例模式下默认 instances/<name>/data；--data-dir 可覆盖）
    └── qingci-bot.db          # SQLite 数据库文件
```

## 技术栈

| 层     | 技术                                                                                                                                         |
| ----- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| 后端    | Python 3.11+（推荐 3.12）+ FastAPI + uvicorn                                                                                                            |
| 平台接入  | 内核统一 OneBot 12 事件模型；输入含 OneBot 11（aiocqhttp 反向 WS，v11\_compat 翻译层）+ OneBot 12（原生反向 WS，事件直通）+ Telegram（Bot API 长轮询），统一 `PlatformAdapter` 契约 |
| LLM   | litellm (统一接口，延迟导入加速启动)                                                                                                                    |
| MCP   | mcp (Model Context Protocol，stdio/HTTP)                                                                                                    |
| 数据库   | SQLModel + Alembic + aiosqlite (WAL 模式)                                                                                                    |
| 定时任务  | APScheduler                                                                                                                                |
| 插件协议层 | qingci\_plugin\_sdk（PluginBase/Matcher/Rule/Permission，主项目薄转发）                                                                             |
| 前端    | Vue 3 + Vite + Pinia                                                                                                                       |
| 桌面    | Electron 壳（spawn Python `--backend`，加载 Web UI；托盘/单实例/启动画面于壳侧）                                                                              |

## 核心模块

### 组合根（`bot/core/composition.py`）

`QingciBot.__init__` 不再手写组件装配：`assemble_bot(bot)` 集中创建全部核心服务（DB/连接/分发器/LLM/插件管理器/DI/会话状态/事件总线/限流器/调度器/工具注册表/知识库/敏感词过滤器）并注册进 DI 容器。`__init__` 只保留配置加载与状态字段初始化。测试可通过注入 fake 实现替换组件，或直接调用 `build_bot()` 便捷入口。

### Bot 主类（`bot/core/bot.py`）

生命周期管理、事件调度、全局钩子（前置/后置中间件）、事件并发限流（Semaphore）。`set_bot()` 将 bot 的 DI 容器登记为进程级引用，`get_bot()` 通过 `container.resolve_sync(QingciBot)` 解析实例，不持有模块级 bot 单例。

### Dispatcher（`bot/core/dispatcher.py`）

- 收集所有已注册 Matcher，按 priority 升序排序

- 依次检查 Rule + Permission，命中则执行 handler

- 无 Matcher 匹配时回退到旧式 `on_message`

- 支持 block 控制是否继续后续 Matcher

- `MessageContext` 由 SDK 提供（字段与主项目历史版本完全一致，另含 `sender_name` 属性与 `platform` 来源平台字段）

- 慢 handler 预警：单次 Matcher 调度（Rule + Permission + handler）耗时超过 `log.slow_handler_threshold_ms` 时记 WARN 日志，并计入该 Matcher 指标的 `slow_count`（阈值 0/负 = 关闭）

### 多平台适配器（`bot/core/platforms/`）

平台协议统一收敛为 `PlatformAdapter` 契约，插件对来源平台无感知；事件归一化为 **OneBot 12 内部模型**（`type`/`detail_type` + 标准消息段，注入 `platform` 字段），回复按 `MessageContext.platform` 路由回对应适配器：

- **`base.py`**：定义 `PlatformAdapter` 契约（适配器名/展示名、启动与关闭、事件上报回调、发送消息、`get_status`/API 透传等），并提供 OneBot 高频群管理动作的便捷方法（`set_group_kick`/`set_group_ban`/`set_group_whole_ban`/`set_group_admin`/`set_group_card`/`set_group_name`/`get_group_member_list`/`get_group_member_info`，经 `_api_action` 映射平台动作名——v11 保持 `set_*` 命名、OneBot 12 映射为 `group.*` 点分命名）

- **`telegram.py`**：Telegram 平台实现——以 Bot API 长轮询（`getUpdates`）接入，由 `platforms.telegram.enabled/token/poll_interval` 控制；收到更新后归一化为 **OneBot 12 消息事件**并注入 `platform: "telegram"`。关键能力：① 群聊解析 `entities`（`mention` / `text_mention`）识别 `@Bot`，命中时写入 v12 `mention` 段（`user_id=self_id`）并置 `is_at_bot`，确保 at 触发模式在 Telegram 群聊生效（私聊由 SDK 规则天然放行）；② `photo` / `image/*` document 归一化为 `image` 段（`file_id`）+ `images`，`voice` → `voice`、`video` / `video_note` → `video` 段，消息 `sub_type` 语义对齐 OneBot（私聊 `friend`）；③ 发送消费 OneBot 12 标准段——`image` → `sendPhoto`、`voice` → `sendVoice`、`video` → `sendVideo`（file\_id / http(s) URL / `base64://` / `data:` / 本地路径，本地与 base64 走 multipart 上传，caption 附着首条媒体），`reply` 段 → 回复指定消息，其余不可渲染的段降级为纯文本并合并连续空白，之外走 `sendMessage`；④ `chat_member` / `my_chat_member` 成员变动归一化为 OneBot `notice`（`group_member_increase` / `group_member_decrease` / `group_admin_set` / `group_admin_unset`，被邀请 `sub_type=invite`），由既有事件 Matcher 消费；⑤ 轮询 offset 采用**整批确认**：先以 `max(update_id)+1` 推进游标再并发消费本批更新，单条处理失败也已被确认，避免失败更新无限重放

- **`OneBotConnection`**（`bot/core/platforms/onebot11.py`，`bot/core/connection.py` 保留兼容再导出）作为「onebot」平台接入 OneBot 11 反向 WebSocket，收到 v11 事件先经 `v11_compat.v11_event_to_v12()` 翻译为 v12 事件再上报（同时保留 `platform`/兼容字段），与原反向 WS 行为兼容，回复路由与附加平台共用同一发送映射

- **`onebot12.py`**：OneBot 12 平台实现——aiohttp 反向 WebSocket 服务端（`platforms.onebot12.enabled/host/port/access_token` 控制），支持 OneBot 12 实现端（NapCat / Lagrange.OneBot 等）原生接入；事件以 v12 标准格式直通 Dispatcher（注入 `platform: "onebot12"`），动作以 JSON-RPC（`{action, params, echo}`）请求并通过 echo 匹配响应，`send_message` 动作消费 v12 段数组原生表达，与 v11 相比省去翻译层

- **`qq.py`**：QQ 官方机器人实现——走 QQ 开放平台公开接口（`platforms.qq.enabled/app_id/app_secret/sandbox/intents` 控制），AppID + AppSecret 换取 `access_token`（默认 7200 秒，提前 60 秒刷新，`Authorization: QQBot <token>`），经 WebSocket 网关（Hello→Identify/Resume→心跳→Dispatch）收事件、经 OpenAPI v2 发消息。关键设计：① 开放平台下发的是不透明 openid 字符串，而核心以整数 ID 组织会话与数据表，故用 `blake2b("g:"|"u:" + openid)` 映射为 63 位正整数——纯函数计算，重启后同一 openid 仍得同一 ID，会话与统计不漂移；反向表供回发消息还原 openid；② 群消息只在 `@机器人` 时推送且正文已被平台去掉 @ 前缀，事件显式携带 `is_at_bot=True`（Dispatcher 对无 `at_list` 的 v12 事件采纳该字段），避免为触发规则注入伪 `mention` 段污染 `plain_text`；③ 被动回复以事件 `d.id` 作 `msg_id` 并递增 `msg_seq`（平台按 msg_id+msg_seq 判重），群聊 5 分钟/5 条、单聊 60 分钟/4 条，超限抛 `QQPassiveWindowError` 而非硬碰平台；④ 富媒体先 `POST /files` 取 `file_info` 再以 `msg_type=7` 发送，单条消息只承载一个媒体故多图拆条；⑤ 同一消息可能重复推送，按 `d.id` 有界去重；⑥ 错误按鉴权/权限/被动窗口/判重分类

- 附加平台（Telegram / OneBot 12 / QQ 官方机器人）启动失败仅记录日志，不阻断主平台（OneBot）可用性。其中「未配置凭据」（`PlatformNotConfigured`，如 QQ 没填 AppID/AppSecret）按 warning 降级：不打 traceback，`/api/bot/status` 的 `platforms[].reason` 上报原因，Web UI 侧边栏显示「未配置」而非「离线」。该异常类必须运行时导入——曾被误放进 `TYPE_CHECKING` 块导致未配置即起崩（1.22.3-rc1），`bot/core/bot.py` 导入处有注释与回归测试锁定

### 事件模型（OneBot 12 内核）

核心统一消费 **OneBot 12 事件模型**——事件以 `{type, detail_type, ...}` 标识（`message` / `notice` / `request` / `meta`），消息以标准 `{type, data}` 段数组表达，媒体统一用 `file_id` 引用。为兼顾存量 OneBot 11 输入与旧插件兼容，采用**双模归一化**：

> **`self_id`** **字段约定**：官方 v12 标准事件携带 `self` 对象（`{platform, user_id}`），而 NapCat 等实现端广泛以扁平 `self_id` 透传。本项目以扁平 `self_id` 为主、缺失时回退读 `self.user_id`（`from_v12_event` 与 `onebot12._on_event` 均已实现），以兼容两类实现端。

- **`bot/core/v11_compat.py`**：纯函数翻译 v11 事件 → v12 事件。`message_type` → `detail_type`、`raw_message` → `alt_message`、`post_type` → `type`，ID 字段字符串化；notice 按 `notice_type`+`sub_type` 细分（`group_increase` → `group_member_increase`、`group_admin`+`set` → `group_admin_set`、`group_ban`+`lift_ban` → `group_member_unban` 等），与 SDK 事件映射表对称。无法识别的事件类型原样返回（防御性，不丢事件）

- **`MessageContext`**（SDK `context.py`）：`from_v12_event` 以 v12 事件构造上下文，保留 v11 兼容字段（`post_type` / `message_type` 由 v12 字段派生），`post_type`/`message_type`/`raw_message` 供存量插件继续读取；`segments` 统一存 v12 标准段

- **消息段双向转换**（SDK `segments.py`）：`Message.from_raw` 嗅探段数组，v11 段（`at`/`at_all`/`record`/`face`/`forward`/`reply: id`）自动归一化为 v12（`mention`/`mention_all`/`voice`/`text`/`reply: message_id`）；`segments_to_v11`/`as_v11_segments()` 提供 v11 兼容视图

- **类型化事件**（SDK `events.py`）：notice/request 解析同时接受 v11（`notice_type`）与 v12（`detail_type`）两种事件 dict，v12 `detail_type` 自动映射回 v11 命名空间，插件侧事件类（`GroupIncreaseNotice` 等）保持不变

### PluginManager（`bot/plugin/manager.py`）

- 插件热加载/卸载/重载（"先建后拆"策略）

- 模块级装饰器自动收集（`on_command` 等）

- 依赖解析（require），循环依赖检测

- 路径白名单：仅允许 `plugins.*` 和 `bot.plugin.builtin.*`

- 加载 SDK 式插件时调用 `qingci_plugin_sdk.paths.set_data_root()` 将插件数据目录重定向到当前实例（协议层转发后，内置插件同样经此路径，实例隔离一致）

- 职责边界：安装/卸载链路（来源拉取、归档安全解压、目录落位、依赖清理）独立在 `bot/plugin/installer.py`（`PluginInstaller`），`PluginManager.install/remove` 为薄委托。安全约束（SSRF 白名单、归档炸弹上限、Zip Slip 预检、插件名穿越校验）集中在该模块，改动时不应绕开

- 门面分组：`PluginManager` 以 mixin 组合承载各职责分组，公开 API 全部留在 manager 门面上——`manager_web.py`（Web 管理页面挂载 / 插件级 Web API / 配置 Schema）、`manager_metrics.py`（Matcher 执行指标）、`_rwlock.py`（热重载读写屏障）、`_loading.py`（加载辅助纯函数：内置插件清单、子指令展开、依赖版本解析、plugin.json 读取、插件类识别）。各分组状态仍由 `PluginManager.__init__` 统一持有，mixin 仅承载方法

### LLMManager（`bot/llm/manager.py`）

- 会话管理：按群聊/用户独立维护对话历史，内存 + 数据库双写

- Token 裁剪：按条数与 Token 双重限制，超出自动裁剪

- 会话摘要：可选的摘要压缩，保留最近 N 轮原文

- 内置聊天插件「大肥鱼」：`/persona` 命令切换人设，会话级覆盖 system\_prompt

### HTML 渲染服务（`bot/html_renderer.py`）

基于 Playwright 无头 Chromium 将 HTML 渲染为 JPEG/PNG，供签到卡等「HTML 模板 → 图片消息」插件复用：

- 可选依赖（`[render]` 分组，含 playwright；需 `playwright install chromium` 下载浏览器），懒加载——未安装/浏览器缺失时渲染能力自动降级不可用（`render_html()` 抛 `HtmlRenderUnavailableError`），框架启动不受影响

- 浏览器惰性启动并复用（进程内单例）；渲染超时（`render.timeout`）控制、失败自动重建浏览器；`close()` 幂等，Bot 停止时自动关闭

- 能力探测 `probe()` 实际启动一次浏览器验证并缓存；`GET /api/bot/status` 的 `render` 字段暴露 `enabled`/`supported`/`available`/`reason`，插件经 `bot.html_renderer` 访问

- 配置节 `render`：`enabled`/`timeout`/`format`（jpeg/png）/`quality`/`default_width`/`default_height`/`device_scale_factor`（输出清晰度倍率）

### Database（`bot/db/`）

- SQLModel 模型定义 + Alembic 迁移管理

- aiosqlite 异步引擎（WAL 模式，提升并发读性能）

- **消息写入缓冲（write-behind）**：`bot/db/write_buffer.py` — 分发主链路对入站消息只做入队（`Database.record_message`，零等待），后台任务按「50 条阈值 / 200ms 窗口」合并为一次批量事务提交，把「每条消息一次 commit」降为「一批一次 commit」，避免 SQLite 写锁串行化直接叠加到消息处理延迟；队列超上限丢弃并计数告警，批量写失败仅记录异常不重试，停机时 `Database.close()` 先 flush 残留再释放引擎

- 批量写入优化（`save_messages_batch`）

- 可配置连接池：文件型 SQLite 默认 `AsyncAdaptedQueuePool(pool_size=5, max_overflow=10)`；读写争用可经环境变量覆盖——`QINGCI_DB_POOL_SIZE` / `QINGCI_DB_MAX_OVERFLOW`（未设保持默认）

- 在线备份（sqlite backup API）

- 索引策略：`messages` 仅保留必要索引——`(group_id, created_at)` 复合（同时覆盖按群查询）、`(platform, message_id, created_at)`、`message_id`、`user_id`、`created_at`；不单独建 `group_id` 索引（复合索引最左前缀已覆盖），减少高频写表的 B-Tree 维护开销

### 会话状态持久化（`bot/core/session_persistence.py`）

`SessionStateManager` 默认纯内存易失（进程重启即丢）。配置节 `session_state` 开启后，把 ttl=0（永不过期）的会话键经序列化在**关闭时**与**周期快照**落盘，跨重启保留：

- `restore_snapshot()`：启动时在首个事件前从 `data_root/<session_state.file>` 恢复，失败仅告警、继续空启动

- `save_snapshot()`：先写临时文件再 `os.replace` 原子替换，避免崩溃损坏快照；写失败不阻断主流程

- 周期快照由 `_session_snapshot_loop` 按 `snapshot_interval`（下限 10s）后台执行，随 `stop()` 退出

### CPU 执行器（`bot/core/cpu_pool.py`）

把会阻塞事件循环的同步 CPU 密集/重 IO 计算卸载到线程池，避免拖累全网事件吞吐：

- `run_cpu(fn, *args)`：等价 `asyncio.to_thread`，返回结果或向上抛异常

- `run_cpu_timed(fn, *args)`：额外返回执行耗时毫秒，便于慢任务观测

- 约定：**必须**为真正阻塞的同步代码使用；库自带 async 能力优先用 async 版本

### 运行指标（`bot/metrics.py` + `api/routes/metrics.py`）

- `GET /api/metrics` 输出 Prometheus 文本格式（`text/plain; version=0.0.4`），与其他管理接口一样受 `api_key` 保护
- **不查数据库**：只读进程内状态（计数器 / 队列长度 / 插件 Matcher 指标），可安全按 15s 间隔高频抓取
- **零依赖**：手写 counter/gauge + 标签子集，不为一个端点引入 `prometheus_client`
- **采集失败不影响被采集进程**：单个插件指标异常只跳过该项，不中断整份导出
- 暴露内容：进程存活/版本、运行与连接状态、运行时长、事件积压与丢弃、消息写入缓冲积压与丢弃、插件数、按 `plugin`/`matcher` 细分的调用量/错误量/慢调用/平均耗时
- HTTP 响应统一经 `GZipMiddleware`（`minimum_size=1024`）压缩，WebUI 静态资源与较大 JSON 均受益

## 生产环境部署

向量检索（RAG）初始化、SQLite → PostgreSQL 迁移与协议端断连恢复见 [docs/DEPLOYMENT.md](../operations/deployment.md)；日常安装与运行见 [docs/SETUP.md](../guide/quick-start.md)。
