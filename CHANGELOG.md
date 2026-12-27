# Changelog

All notable changes to Qingci-Bot CE will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## \[1.25.0-beta2] - 2026-12-27（预发布：飞书/Lark 适配器、API 稳定性修复、插件测试加固与架构去重）

第二个 `1.25.0` Beta 预发布版，汇聚了自 `1.25.0-beta1` 以来合入的新平台接入、稳定性修复、测试加固与代码复用重构（`#150`–`#154`），升级无需修改现有配置文件。

### Added

- **零新增依赖飞书 / Lark 官方开放平台适配器（`#152`，[feishu.py](bot/core/platforms/feishu.py) / [config.py](bot/config.py) / [Settings.vue](web/src/views/Settings.vue) / [SetupWizard.vue](web/src/views/SetupWizard.vue)）**：
  - 采用官方 WebSocket 长连接模式（无需公网 IP / Webhook），内建纯 Python `pbbp2` Protobuf 编解码器，支持控制帧 ping/pong 心跳、多帧分片重组、`gzip` 解压与 3 秒内 ACK 回包
  - 支持 `tenant_access_token` 缓存与提前刷新、鉴权错码自动重试、`im.message.receive_v1` 事件归一化（`text` / `post` / `image` / `audio` / `file` / `media` / 回复段 / 群 `@机器人`）、`blake2b` 稳定 ID 映射、有界 `event_id` 去重与自身消息过滤
  - `send_msg` 支持回复与直发、原始 `oc_`/`ou_` ID、图片 / 语音（Opus）/ 文件上传；`call_api` 支持 `get_image` / `get_file`（返回 `data:` URI）、`get_group_info`、`delete_msg` 与 `/` 原始接口透传；完整接入多实例、配置向导、Web UI、[qingci-bot-ce.spec](qingci-bot-ce.spec) 打包清单与平台文档
- **插件系统核心模块单元测试加固与文档同步（`#151`）**：
  - 为 `manager_web.py`、`watcher.py`、`installer.py` 补齐高覆盖单元测试（覆盖率分别提升至 94% / 94% / 90%），并同步配置示例与插件开发文档

### Changed

- **跨平台与内置插件复用重构（`#154`，[base.py](bot/core/platforms/base.py) / [\_runtime.py](bot/plugin/builtin/_runtime.py) / [\_deps.py](api/routes/_deps.py) / [platforms.js](web/src/utils/platforms.js)）**：
  - 收敛平台单一事实源与公共原语（`EXTRA_PLATFORM_NAMES`、`build_extra_platforms`、`_run_api_call_hooks`、`stable_hash_id`、`lru_put`、`guess_mime`、`decode_inline_or_file_media`），消除 `composition.py`、`bot.py`、`instances.py` 中的重复平台列表与手写 5×5 `PLATFORM_DEFAULT_OVERLAY` 矩阵，并顺带补齐 OneBot 12 `on_calling_api` 钩子能力
  - 抽取 `BuiltinRuntimeMixin`（统一 `imagegen` / `voice` / `knowledge` / `reminder` / `memory` 工具绑定与事件发布）、`api/routes/_deps.py`（统一路由层 `get_bot_or_none` / `require_bot`）与 `web/src/utils/platforms.js`（统一 `Instances.vue` / `SetupWizard.vue` / `Settings.vue` 平台元数据）；25 个存量文件净减 342 行，测试覆盖率升至 `73.95%`
- **CI / Release 打包稳定性优化（`#150`）**：
  - GitHub Actions Release 与 CI 工作流改用官方 Electron 镜像并增加 `electron-builder` 重试机制，避免海外 runner 拉取镜像瞬断导致打包失败

### Fixed

- **修复插件静态页面 `RuntimeError: No response returned.`（`#153`，[server.py](api/server.py) / [PluginManager.vue](web/src/views/PluginManager.vue)）**：
  - 将安全响应头中间件由 Starlette `BaseHTTPMiddleware` 替换为纯 ASGI `_SecurityHeadersMiddleware`，根治 `GZipMiddleware` 缓冲期间客户端取消/断连触发的异常；同时为 `tryOpenPluginFromQuery()` 增加同名插件去重并补齐 `drawerUrl` 末尾斜杠避免额外 `307` 重定向
- **修复插件热重载与多页面挂载缺陷（`#151`）**：
  - 修复 `manager_web.py` 多页面挂载顺序遮蔽子路径入口问题，以及 `watcher.py` 新增文件单次轮询被重复加入重载列表的问题

## \[1.25.0-beta1] - 2026-12-24（预发布：富媒体工具闭环、定时提醒插件、RAG 实用化与 Web UI 升级）

第一个 `1.25.0` Beta 预发布版，汇聚了自 `1.24.0` 正式版以来合入的全部新特性、改进与修复（`#136`, `#145`, `#146`, `#147`, `#148`），升级无需修改现有配置文件。

### Added

- **Agent 富媒体工具附件闭环（[tools.py](bot/llm/tools.py) / [manager.py](bot/llm/manager.py) / [imagegen](bot/plugin/builtin/imagegen/__init__.py) / [voice](bot/plugin/builtin/voice/__init__.py) / [chat](bot/plugin/builtin/chat/__init__.py)）**：
  - `ChatCallContext` 新增 `platform` 与 `attachments`，导出 `add_reply_attachment()` 与 `get_reply_attachments()`；`chat()` / `chat_stream()` 新增 `platform`、`attachments_out` 及 `on_attachment` 回调
  - `image_generate` 与新增的 `voice_speak` LLM 工具直接挂载 v12 富媒体消息段随对话回复一并发出，避免原始 base64 泄漏至模型上下文，并在已附带语音段时跳过重复自动 TTS
  - `/api/ws/chat`（[server.py](api/server.py)）推送 `type="attachment"` 帧并在 ChatLab（[ChatLab.vue](web/src/views/ChatLab.vue)）气泡内直接渲染图片与音频控件
- **内置 `reminder` 定时提醒插件（[reminder](bot/plugin/builtin/reminder/__init__.py) / [parser.py](bot/plugin/builtin/reminder/parser.py) / [store.py](bot/plugin/builtin/reminder/store.py)）**：
  - 纯 Python 中文/标准时间解析（相对时间、`半小时后`/`一刻钟后`、ISO、`今天`/`明天`/`后天`、`每天`/`每周` cron），线程安全 SQLite WAL 持久化（兼容 OpenID），支持重启自动恢复与逾期宽限处理
  - 支持 `/remind` / `/提醒`、用户隔离的 `reminder_create` / `reminder_list` / `reminder_cancel` 工具、`EventBus` 事件、5 个插件 Web API 与零外部依赖管理页（[index.html](bot/plugin/builtin/reminder/web/index.html)）
  - 完整接入能力提示词、`bot.get_status()`、`/status`、Prometheus 零 DB 指标、Dashboard 与 [qingci-bot-ce.spec](qingci-bot-ce.spec) 打包清单
- **RAG 知识库实用化升级（[extractors.py](bot/rag/extractors.py) / [knowledge.py](bot/rag/knowledge.py) / [knowledge](bot/plugin/builtin/knowledge/__init__.py)）**：
  - 多格式文件上传与解析导入：新增 `POST /api/plugin-web/knowledge/upload` 与 `import_file` 导出服务，支持 `.txt` / `.md` / `.markdown` / `.docx`（含 ZIP 炸弹防护）/ `.pdf`（`pypdf>=7.2.0,<8`）/ `.html` / `.htm` / `.csv` / `.json`（10MB 分块限流，超限返回 413）
  - BM25 + 向量混合检索：`KeywordKnowledgeStore` 升级纯 Python BM25；新增 `HybridKnowledgeStore`（BM25 + LanceDB 并发检索 + 加权 RRF，向量异常或为空自动降级 BM25）；`RAGConfig.mode` 扩展支持 `hybrid` 与 `hybrid_alpha` / `rrf_k` / `include_global`
  - 群组命名空间隔离：默认 `global` 兼容根目录，其余命名空间存放于 `namespaces/<ns>/`；`ChatPlugin.build_system_prompt()` 与 `kb_search` 按当前会话自动隔离防跨群泄露；`/kb` 新增 `namespaces`（别名 `ns`）与 `--ns` / `--ns current` / `--all`；升级零依赖「知识库管理」页面（[index.html](bot/plugin/builtin/knowledge/web/index.html)）支持命名空间切换与拖拽上传，并在 [ChatConfig.vue](web/src/views/ChatConfig.vue) 新增「知识库（RAG）」可视化配置卡片
- **Web UI 仪表盘与对话调试台增强（[Dashboard.vue](web/src/views/Dashboard.vue) / [PluginManager.vue](web/src/views/PluginManager.vue) / [ChatLab.vue](web/src/views/ChatLab.vue)）**：
  - Dashboard 新增 6 项「核心能力状态」卡片；PluginManager 支持 `?open=<name>` 直达插件管理抽屉；ChatLab 支持实时可折叠工具调用轨迹与耗时展示，以及选图/粘贴图片多模态调试输入

### Changed

- **依赖维护与打包同步**：升级 Electron 至 `45.8.1`（`#136`）、Web 前端 10 项小版本依赖（`#145`），同步 `av>=13.0,<19` 与 `ruff==0.17.8`（`#146`），新增纯 Python `pypdf>=7.2.0,<8`（`#148`）并纳入 [qingci-bot-ce.spec](qingci-bot-ce.spec)

### Fixed

- 修复 LanceDB OSS 不支持 `rename_table` 导致向量重建/增量写入失败的问题，改用 `create_table(..., mode="overwrite")` 原子覆盖，并兼容旧版无 `namespace` 列的向量表

## \[1.24.0] - 2026-12-20（正式版：多引擎语音收发、记忆全链路与全插件框架联动升级）

1.24.0 正式版汇聚了 `beta1`–`beta3` 全部特性、改进与修复，自 `1.23.2` 升级无需修改配置文件。

### Added

- **多引擎语音收发（STT / TTS）与跨平台自动转码（`bot/audio/` / [voice](bot/plugin/builtin/voice/__init__.py)）**：
  - 自动适配各平台语音格式（QQ 官方 SILK v3、Telegram OGG/Opus、OneBot MP3/SILK），优先 PyAV + `pilk`，回退系统 `ffmpeg`
  - 多引擎 STT（OpenAI 兼容 Whisper / SenseVoiceSmall、本地离线 `sherpa-onnx`、自定义 HTTP）与多引擎 TTS（Edge-TTS、OpenAI 兼容、GPT-SoVITS、Fish Audio），支持 `off` / `reply_voice` / `always` 回复策略、`/tts` 命令及 Web UI 配置面板
- **记忆插件全链路联动升级（[memory](bot/plugin/builtin/memory/__init__.py) / [index.html](bot/plugin/builtin/memory/web/index.html)）**：
  - 新增 `MemoryPlugin.Config` 可视化配置与全生命周期热同步、周期后台演化、`ChatCallContext` 用户隔离记忆工具（`memory_search` / `memory_save` / `memory_forget`）、跨插件 `export()` 与 `memory.*` 事件
  - 扩展记忆 Web API、升级交互式「记忆星图」管理台，并在 ChatLab（[ChatLab.vue](web/src/views/ChatLab.vue)）集成实时记忆与情绪面板
- **框架生命周期与配置热更新底座（[event_bus.py](bot/core/event_bus.py) / [scheduler.py](bot/core/scheduler.py) / [manager.py](bot/plugin/manager.py)）**：
  - `EventBus` 支持按 `owner` 归属订阅并在插件卸载时自动批量退订；`BotScheduler` 支持按归属暂停/恢复定时任务；`PluginManager.disable()` / `enable()` 同步治理调度任务与 `@llm_tool`；禁用插件的 Web API 统一拦截返回 `503`
  - 新增 `QingciBot.reload_runtime_services()` 支持 `knowledge_store` 与 `rate_limiter` 配置热更新并广播 `rag.reloaded`
- **内置功能插件联动、可观测性与模板对齐**：
  - `knowledge`（[knowledge](bot/plugin/builtin/knowledge/__init__.py)）新增 `kb_search` 工具、跨插件 `export()`、`knowledge.*` 事件、7 个 Web API 与零依赖「知识库管理」页面（已纳入打包清单）
  - `imagegen`（[imagegen](bot/plugin/builtin/imagegen/__init__.py)）新增受开关门控的 `image_generate` 工具（含 `base64://` 防上下文注入保护）、`export()` 与事件；`voice` 导出服务并与 `chat` 插件启停状态联动
  - `bot.get_status()`、`/status` 与 Prometheus `/api/metrics`（零 DB 查询）统一展示记忆、知识库、语音、绘图与插件禁用状态；升级 [plugins/\_template/\_\_init\_\_.py](plugins/_template/__init__.py)

### Changed

- **消除跨插件硬耦合与补齐能力提示词**：群配置缓存失效改走 `EventBus`（`group.config_changed`）；`admin.on_config_update()` 自动刷新 LLM 探测缓存；[capabilities.py](bot/plugin/builtin/chat/capabilities.py) 动态反映长期记忆、知识库、语音与绘图真实启停状态
- **预发布流水线支持**：Release 工作流与 Linux 打包/校验脚本扩展支持 `beta` / `alpha` 预发布标签，正式版自动发布为 Latest 并推送 Docker `latest` 镜像

### Fixed

- 统一复用 `bot.plugin._loading._BUILTIN_PLUGINS`，防止内置插件 `memory` / `voice` 被 API 误删
- 修复热重载竞态与工具注销误伤（`ToolRegistry.unregister(..., handler=...)` 与实例级调度归属）、流式对话摘要路径用户消息重复落库及 ChatLab 在 `chat` 禁用时的调用保护
- 修复模板插件热重载工具重名冲突（完整逐项记录见下方 `1.24.0-beta1`–`beta3`）

## \[1.24.0-beta3] - 2026-12-14（预发布：全插件与框架联动性全面升级）

第三个 `1.24.0` Beta 预发布版，系统性补齐框架插件生命周期治理与配置热更新底座，并完成 `knowledge`、`imagegen`、`voice`、`chat`、`admin` 全内置插件与可观测性、开发模板的联动升级，自 `1.24.0-beta2` 升级无需修改配置文件。

### Added

- **框架级生命周期与热更新底座（[event_bus.py](bot/core/event_bus.py) / [scheduler.py](bot/core/scheduler.py) / [manager.py](bot/plugin/manager.py)）**：
  - `EventBus.subscribe()` / `subscribe_sync()` 新增 `owner` 归属标记与 `unsubscribe_by_owner()`，插件卸载时自动批量退订防止幽灵回调
  - `BotScheduler` 新增按插件归属暂停/恢复定时任务（`pause_jobs_by_owner` / `resume_jobs_by_owner`），`PluginManager.disable()` / `enable()` 同步暂停恢复调度任务并暂撤/恢复 `@llm_tool` 工具；禁用插件的 Web API 统一返回 `503`（[webapi.py](bot/plugin/webapi.py)）
  - 新增 `QingciBot.reload_runtime_services()`（[bot.py](bot/core/bot.py) / [composition.py](bot/core/composition.py)），全局配置变更时自动热重建 `knowledge_store` 与 `rate_limiter` 并广播 `rag.reloaded` 事件，不再需要重启 Bot
- **知识库插件全套深度联动（[knowledge](bot/plugin/builtin/knowledge/__init__.py) / [index.html](bot/plugin/builtin/knowledge/web/index.html)）**：
  - 新增 `kb_search` LLM Function Calling 工具、`search` / `add_document` / `remove_document` / `list_documents` / `reload` / `stats` 跨插件服务导出，以及 `knowledge.*` 事件总线通知
  - 新增「知识库管理」插件 Web 管理页与 7 个插件 Web API（含文档列表、原文读取与路径穿越防御、增删/覆盖、检索调试、重建索引），同步纳入 [qingci-bot-ce.spec](qingci-bot-ce.spec) 打包清单
- **AI 绘图与语音插件深度联动（[imagegen](bot/plugin/builtin/imagegen/__init__.py) / [voice](bot/plugin/builtin/voice/__init__.py)）**：
  - `imagegen` 新增受 `image.enabled` 与插件启停门控的 `image_generate` 对话工具（禁止向 LLM 上下文注入原始 `base64://` 数据）、`generate` / `is_enabled` / `status` 服务导出与 `imagegen.generated` 事件
  - `voice` 导出 `synthesize` / `transcribe` / `list_voices` / `status` 并发布 `voice.synthesized` 事件；`chat` 插件校验 `voice` 插件启停状态，禁用 `voice` 时同步停用对话语音收发
- **统一可观测性与插件模板升级**：
  - `bot.get_status()` 新增 `capabilities` 汇总；`/status` 管理命令输出已启用的知识库 / 语音 / 绘图状态行；Prometheus 端点导出 `qingci_bot_plugins_disabled` 与 `rag` / `voice` / `imagegen` 内存指标（零 DB 查询）
  - 升级插件开发模板（[plugins/\_template/\_\_init\_\_.py](plugins/_template/__init__.py)），示范 `Config` Schema、热重载安全工具注销、`on_config_update` / `on_disable` / `on_enable`、`export()` 与 `EventBus` 归属订阅

### Changed

- **消除跨插件群配置缓存硬耦合（[chat](bot/plugin/builtin/chat/__init__.py) / [admin](bot/plugin/builtin/admin/__init__.py) / [group.py](api/routes/group.py)）**：`chat` 订阅 `group.config_changed` 事件失效群缓存，`/group` 命令与群配置 API 优先走 `EventBus` 广播（无订阅者时回退）；`admin.on_config_update()` 自动刷新 LLM 探测缓存
- **能力提示词如实反映系统装配（[capabilities.py](bot/plugin/builtin/chat/capabilities.py)）**：动态注入知识库（RAG）、语音收发与 AI 绘图的真实启停状态

### Fixed

- **修复 ChatLab 在 `chat` 插件禁用时的越权调用**：[api/server.py](api/server.py) 在复用 `chat.build_system_prompt()` 前检查插件启用状态
- **修复模板插件热重载工具重名冲突**：`plugins/_template/__init__.py` 为手动注册的工具补齐 `replace=True` 与按 `handler` 校验注销

## \[1.24.0-beta2] - 2026-12-13（预发布：记忆插件与系统全链路联动优化）

第二个 `1.24.0` Beta 预发布版，全面打通内置 `memory` 记忆插件与框架、LLM 工具调用、事件总线、插件配置、可观测指标、记忆星图及 ChatLab 对话调试台的双向联动，自 `1.24.0-beta1` 升级无需修改配置文件。

### Added

- **记忆插件可视化配置与全生命周期热同步（[memory](bot/plugin/builtin/memory/__init__.py)）**：
  - 新增 `MemoryPlugin.Config` Pydantic Schema，支持在 WebUI「插件管理 → 记忆 → 配置」抽屉直接调整开关、注入字符上限、召回条数、衰减/晋升/归并参数并即时热生效（兼容旧版 `plugins.memory.emotion.enabled` 嵌套配置）
  - 实现 `on_disable` / `on_enable` / `on_config_update`：禁用或配置关闭时自动交还 `LLMManager` 记忆提供方、注销工具并停止定时演化，启用后恢复全部绑定；全局配置更新（`PUT /api/config`）同步通知插件刷新
  - 接入 `BotScheduler` 周期后台演化任务（即使长时段无对话也按半衰期衰减与全员归并）
- **用户隔离的 Function Calling 记忆工具与协程上下文（[tools.py](bot/llm/tools.py) / [manager.py](bot/llm/manager.py)）**：
  - 新增 `ChatCallContext`（`ContextVar`）在 `chat()` / `chat_stream()` 调用期间向工具暴露当前会话用户身份
  - 注册 `memory_search`、`memory_save`、`memory_forget` 三个工具（不向模型暴露 `user_id` 参数，严格按当前用户隔离，防提示词注入越权）
- **跨插件服务导出、事件广播与能力提示词联动**：
  - 通过 `self.export()` 对外暴露 `recall`、`remember`、`forget`、`list_memories`、`get_emotion`、`stats` 服务接口
  - 通过 `EventBus` 在记忆写入、删除、清空、层级调整、演化与情绪变动时发布 `memory.*` 事件
  - [capabilities.py](bot/plugin/builtin/chat/capabilities.py) 在对话提示词能力边界段自动反映长期记忆是否启用
- **可观测性与 Web 管理交互升级**：
  - Prometheus 指标端点 `/api/metrics`（[metrics.py](bot/metrics.py)）零 DB 查询导出 `qingci_bot_memory_*` 活跃度与召回/注入/情绪/提炼/摘要/工具调用计数器；`bot.get_status()` 与 `/status` 管理命令同步展示记忆服务状态与统计
  - 扩展记忆 Web API（`list` / `emotion` / `add` / `tier` / `delete` / `clear` / `evolve`），将「记忆星图」（[index.html](bot/plugin/builtin/memory/web/index.html)）升级为可点击查看详情与用户情绪、升降级、删除、新增及立即演化的交互式管理台
  - WebUI「对话调试台」（[ChatLab.vue](web/src/views/ChatLab.vue)）集成实时记忆与情绪面板，每轮流式回复后自动刷新并支持单条删除或一键清空调试记忆

### Fixed

- **修复内置插件防卸载白名单漂移**：[api/routes/plugin.py](api/routes/plugin.py) 统一复用 `bot.plugin._loading._BUILTIN_PLUGINS`，防止 `memory` / `voice` 被 `DELETE /api/plugin/{name}` 误删
- **修复热重载竞态与工具注销误伤**：`MemoryPlugin` 使用实例级调度任务归属标识与 `ToolRegistry.unregister(..., handler=...)` 校验，确保热重载时旧实例 `on_unload()` 不会顶掉新实例的绑定
- **修复流式对话摘要路径用户消息重复落库**：`LLMManager.chat_stream()` 触发摘要重写历史时跳过独立的用户消息落库，与 `chat()` 行为保持一致

## \[1.24.0-beta1] - 2026-12-09（预发布：多引擎语音收发 STT/TTS 与跨平台自动转码）

首个 `1.24.0` Beta 预发布版，新增完整的语音收发能力（默认关闭，向后兼容），涵盖多引擎 STT/TTS、跨平台自动转码、聊天闭环、`/tts` 命令与 Web UI 配置面板。

### Added

- **核心音频服务与跨平台自动转码（`bot/audio/`）**：
  - 统一音频格式探测与转码：QQ 官方发送自动转 **SILK v3**、Telegram 自动转 **OGG/Opus**、OneBot 支持直传 MP3 或可选转 SILK；优先使用 PyAV + `pilk`（新增可选依赖组 `qingci-bot-ce[voice]`），无 PyAV 时回退系统 `ffmpeg`
  - **多引擎 STT（语音转文字，收语音）**：支持 OpenAI 兼容接口（OpenAI Whisper / Groq Whisper / 硅基流动 SenseVoiceSmall，可回退复用主 LLM 密钥与地址）、本地离线 `sherpa-onnx` 与自定义 HTTP 接口；自动按平台下载语音（QQ 官方优先 `wav_url` 免解码、Telegram `get_file`、OneBot `get_record`/`get_file`）
  - **多引擎 TTS（文字转语音，发语音）**：支持 **Edge-TTS**（免费免 Key，内置常用中文音色）、OpenAI 兼容 `/v1/audio/speech`（OpenAI / 硅基流动 CosyVoice）、自部署 **GPT-SoVITS** 与 **Fish Audio**；支持朗读前自动清理 Markdown/代码块/URL
- **聊天语音收发闭环与内置 `voice` 插件**：
  - 纯语音消息自动触发聊天并经 STT 转写后送入 LLM，支持三种语音回复策略（`off` / `reply_voice` 收到语音回语音 / `always`），超长回复或合成/转码失败自动回退纯文本
  - 新增内置 `voice` 插件，提供 `/tts <文本>`（别名 `/语音`）与 `/tts 音色` 命令
- **Web UI 语音配置与预发布流水线支持**：
  - 「LLM 配置」页新增「语音收发（STT / TTS）」配置卡片，支持按所选引擎动态切换对应参数，密钥自动脱敏保存
  - Release 流水线与 Linux 打包/校验脚本扩展支持 `beta` / `alpha` 预发布标签，自动标注 GitHub Release 为 **Pre-release** 且不替换 Latest

## \[1.23.2] - 2026-12-07（正式版：Web UI「青瓷·墨夜」升级、无障碍加固、SDK 1.16 与 QQ/记忆修复）

1.23.2 正式版汇聚了 `rc1`–`rc5` 全部改进与修复，自 `1.23.1` 升级无需改配置。

### Changed

- **Web UI「青瓷·墨夜」视觉升级与交互优化**：收敛为深墨夜层级表面与青瓷金/天青配色体系，移除背景漂移与静态卡片悬停跳动，建立三档正文尺度与 `tabular-nums` 对齐，仪表盘去水印与卡片嵌套；将「系统设置」与「LLM 配置」的保存操作移至固定页头右上角常驻，无需滑到底部即可保存
- **Web 前端现代化与无障碍全面加固**：通用抽屉升级为原生 `<dialog>.showModal()`；补齐全站 46 处 `<label for/id>`、5 处表格 `<caption>`/`scope`、页签 ARIA 角色、路由 `document.title` 同步、Skip Link、Toast 实时区域与关闭按钮、标准 `scrollbar-color`、全局 `:focus-visible` / `forced-colors` / `prefers-reduced-motion` 及长日志 `content-visibility: auto`
- **升级插件 SDK 至 `qingci-plugin-sdk >= 1.16.0` 与依赖更新**：同步升级插件协议层与 `bot/plugin/abi.py` ABI 范围，合并 Electron `45.6.0`、Web 前端与 CI Action 更新，升级 `filelock >= 4.3.0` 修复 CVE
- **内置 `memory` 插件事实提炼增强与日志可观测性**：按句子/子句过滤疑问句，扩展职业身份、地域、过敏/忌口、学习、宠物与习惯等高价值个人事实规则，新增记忆落库记 `INFO` 日志

### Fixed

- **修复 QQ 官方机器人 Resume 后误报离线**：`QQAdapter` 收到网关 `RESUMED` 事件（或补发期间消息先达）时恢复 `_ready = True`、归零连续错误计数并刷新心跳，修复挂机数小时后 `/status` 与 Web 面板一直显示「离线 / 等待平台连接」的问题
- **修复 QQ 官方机器人 / OneBot 12 非数字 OpenID 导致记忆插件失效**：引入 `normalize_scope_id()` 兼容数字 ID 与非数字 OpenID（存量 `memory.db` 无需迁移），修复对话注入、观察、`/memory` 命令及超管鉴权中的 `int(user_id)` 报错
- **修复全站 Web UI 逐页缺陷与后端细节**：修复中文输入法（IME）按回车误提交、消息会话行嵌套按钮、移动端侧边栏/操作栏/实例表格布局、Toast 堆叠与 404 面包屑、各页面接口失败错误态、`main.py --no-bot` 未初始化数据库表及敏感词 `data/` 路径重复拼接（完整逐项记录见下方 `1.23.2-rc1`–`rc5`）

## \[1.23.2-rc5] - 2026-12-07（预发布：修复 QQ 官方机器人 Resume 误报离线与配置页右上角常驻保存）

修复 QQ 官方机器人挂机触发网关重连（`op=7` / `RESUMED`）后误报离线的问题，并优化配置页保存按钮交互，自 `1.23.2-rc4` 升级无需改配置。

### Fixed

- **修复 QQ 官方机器人 Resume 后误报离线**：[qq.py](bot/core/platforms/qq.py) 收到网关 `RESUMED` 事件时恢复 `self._ready = True`、归零连续错误计数并刷新心跳时间（仅在曾触发断连告警时广播重连），且在 Resume 补发期间若业务消息先于 `RESUMED` 到达亦提前标记就绪，修复挂机数小时后 `/status` 与 Web 面板左下角一直显示「离线 / 等待平台连接」的问题

### Changed

- **配置页保存按钮常驻右上角**：将「系统设置」的「保存设置」（含未保存更改提示）与「LLM 配置」的「测试连接 / 保存配置」统一移至固定页头（`.page-header`）右上角，长页面滚动任意位置均可直接保存，并移除底部冗余的「保存更改」卡片

## \[1.23.2-rc4] - 2026-12-06（预发布：Web UI「青瓷·墨夜」视觉升级与记忆插件优化）

汇聚 Web 管理端视觉设计重构与内置 `memory` 插件跨平台兼容和事实提炼增强，自 `1.23.2-rc3` 升级无需改配置。

### Changed

- **Web UI「青瓷·墨夜」视觉升级**：收敛高模糊霓虹风格为深墨夜层级表面（`#090d14` / `#0f1520` / `#121926`）与青瓷金 + 天青配色体系，移除背景循环漂移动画与静态卡片悬停跳动；建立三档正文尺度与 `tabular-nums` 数字对齐，全站清理 `transition: all`；仪表盘去除装饰水印与卡片套卡片嵌套（插件列表改为细分隔线行、用量柱状图增加水平参考线、双列顶部对齐、窄屏自动单列），优化移动端顶栏与登录页排版
- **内置 `memory` 插件事实提炼增强与日志可观测性**：`extract_facts` 改为按句子/子句过滤疑问句（避免句尾带问号时整句丢弃），新增显式记住变体、职业身份（白名单后缀防误判）、居住地/籍贯、过敏/忌口、学习内容、宠物与日常习惯等高价值事实规则；新增记忆落库升级为 `INFO` 日志，注入提示词记 `DEBUG` 日志

### Fixed

- **修复 QQ 官方机器人 / OneBot 12 非数字 OpenID 导致记忆插件失效**：引入 `normalize_scope_id()` 统一兼容数字 ID 与非数字 OpenID（数字字符串与 `int` 等价映射，存量 `memory.db` 无需迁移），修复 `augment_prompt` / `observe_turn` / `manage_history` / `/memory` 全命令及超管鉴权中的 `int(user_id)` 硬转换报错

## \[1.23.2-rc3] - 2026-12-06（预发布：Web 前端现代化与无障碍全面加固）

基于 Modern Web Guidance 对全站 Web 前端界面完成系统性现代化改造与可访问性加固，自 `1.23.2-rc2` 升级无需改配置。

### Changed

- **通用抽屉升级为原生 `<dialog>.showModal()`**：[Drawer.vue](web/src/components/Drawer.vue) 迁移至原生模态 `<dialog>`（Top Layer、`overscroll-behavior: contain`、`closedby="any"` 及不支持浏览器的指针坐标回退、`<h1 class="drawer-title">` 与 `@starting-style` 过渡），移除手写焦点循环与 `body.style.overflow` 锁定
- **全局样式、对比度与动效偏好**：[main.css](web/src/styles/main.css) 补充标准 `scrollbar-color`（低版本回退置入 `@supports not` 块）、提亮 `--text-muted` 与控件边框 `--border-control` 以满足 WCAG AA 对比度、改用 `100dvh` 视口高度与 `.page-body` 容器查询（`@container`）、全局补齐 `:focus-visible`、Windows 高对比度（`forced-colors: active`）与 `prefers-reduced-motion: reduce` 适配，并为长日志行启用 `content-visibility: auto`
- **SPA 页面标题、导航与 Toast 可访问性**：路由切换自动更新 `document.title`；侧边栏补齐 Skip Link、`aria-label="主导航"` 与装饰图标 `aria-hidden="true"`；Toast 容器补充 `role="region"` / `aria-live` / `role="alert"` 与手动关闭按钮；`AppSlider` 改用 `touch-action: pan-y` 保留纵向滚动；`stores/app.js` 与测试工具清理 `legacy-scan` 检出的旧模式

### Fixed

- **中文输入法（IME）按回车误提交**：对话调试、消息日志搜索、群组添加、实例新建/重命名与插件市场源地址输入框统一改为 `@keydown.enter` 并过滤 `isComposing` 组合态按键
- **表单标签、表格、页签与交互嵌套语义**：全站 46 处表单 `<label>` 补齐 `for`/`id` 关联；全站 5 处数据表补齐 `.visually-hidden` `<caption>` 与 `<th scope="col">`；插件管理与消息日志页签补齐 `role="tablist"` / `role="tab"` / `aria-selected`；修复消息日志会话列表项内 `<div role="button">` 嵌套删除 `<button>` 的结构问题；登录页与首次配置向导补齐 `<main>`、`<h1>`、密码显隐切换与语义化 `<progress>`

## \[1.23.2-rc2] - 2026-12-06（预发布：升级 qingci-plugin-sdk 1.16.0 与依赖更新）

同步升级插件协议层至 `qingci-plugin-sdk 1.16.0` 并合并近期依赖更新，自 `1.23.2-rc1` 升级无需改配置。

### Changed

- **升级插件 SDK 至 `qingci-plugin-sdk >= 1.16.0`**：同步提升 `pyproject.toml` 依赖下界与 `bot/plugin/abi.py` ABI 范围，引入并发多模态图片解析与本地魔数校验、`@llm_tool` 自动 JSON Schema 推断、热路径 `MatcherContext` 单次构造与 `ContextVar` 协程级收集栈隔离、v11 媒体段嗅探与 CQ 码反转义、v12 非数字 OpenID 保留、`SUPERUSER`/`ADMIN` 跨类型 ID 匹配、取反规则 `ctx` 还原及 `I18n` 多语言分桶回退
- **依赖与构建链更新**：合并 Dependabot 依赖更新（Electron `45.4.1 → 45.6.0`、Web 前端依赖组更新、`docker/setup-qemu-action v3 → v4`）

## \[1.23.2-rc1] - 2026-12-05（预发布：全站 Web UI 逐页巡检修复与 `--no-bot` 数据库初始化）

对全站 13 个 Web 管理界面进行了系统性巡检与修复，自 `1.23.1` 升级无需改配置。

### Fixed

- **插件市场卡片与全站操作栏响应式布局**：收窄全局 `.action-bar` 换行规则至小屏卡片头（`≤ 640px`），修复 ≤ 1100px 视口下插件市场卡片被挤压成窄竖条及多页标题栏按钮异常换行的问题；插件市场卡片新增自适应换行并修正切换源占位符文案
- **实例管理与对话调试交互修复**：实例列表表格增加横向滚动容器防裁切、状态文案改为「当前激活 / 未激活」避免与 Bot 启停状态混淆、重命名由原生 `window.prompt()` 改为表格内联编辑；对话调试底部输入框补齐暗色主题样式
- **移动端侧边栏与全局样式细节**：修复 ≤ 768px 侧边栏缩略标题裁切、状态胶囊竖排折行与平台状态区塌陷；移除表单标签强制大写（保留 `config.yaml` / `Bot 名称` 原始大小写）；增强禁用按钮灰显辨识度；修正未定义 CSS 变量 `--border` / `--font-sans`
- **Toast、面包屑、错误态与页面完善**：Toast 队列移至右上角顶栏下方并修复重复堆叠弹出与动画偏移；修复 404 页面面包屑误显示「仪表盘」并去除重复页头；仪表盘 / 群组配置 / 消息日志 / 审计日志在接口失败时展示明确错误态与重试按钮；LLM 配置页新增「启用工具调用」开关与底部保存卡片；首次引导第 2 步「自定义」与关于页第 5 项特性卡片跨列对齐；登录页在服务端未启用鉴权时提供提示与「返回首页」入口；移除 `<meta>` CSP 中无效的 `frame-ancestors` 指令消除控制台报错
- **后端 `--no-bot` 模式与敏感词路径**：`main.py --no-bot` 启动时补充初始化数据库表（修复仅启动 Web UI 时多接口报 `no such table`）；解析 `data/` 相对路径时去重前缀，修复 `data/data/sensitive_words.txt` 路径拼接错误

## \[1.23.1] - 2026-12-04（补丁版：/help 卡片双列视觉重构与自适应高度防截断）

聚焦 `/help` 图片输出质量与完整度优化，自 `1.23.0` 升级无需改配置。

### Changed

- **重做 `/help` 帮助卡片视觉与布局**：对齐 Web UI 深海星空暗色风格（径向光晕背景、渐变玻璃卡片、按分类着色的「管理 / 对话 / 记忆 / 工具」徽章、命令等宽胶囊标签、左侧蓝线收束的子命令区、顶部统计 Header 与底部用法 Footer）；多插件总览改为 `1040px` 双列贪心均衡网格并默认 `2x` 高清渲染，单插件筛选（如 `/help memory`）自动切回 `720px` 单列居中卡片；单页高度预算收紧至 `1600px` 并在多页时标注 `第 X / Y 页`

### Fixed

- **修复 `/help` 图片估算高度偏小导致的底部截断**：`HtmlRenderer.render_html()` 新增 `full_page` 参数，Playwright 路径原生启用 `full_page=True` 去掉固定 `clip`，Electron 本地渲染桥接（`render_server.js`）在布局完成后动态读取 `scrollHeight` 并调整窗口高度再截屏

## \[1.23.0] - 2026-12-04（正式版：记忆与情绪系统、macOS 支持、多平台向导与桌面瘦身）

1.23.0 正式版汇聚了 `rc1`–`rc10` 全部特性、安全加固与体验优化，自 `1.22.4` 升级无需改配置。

### Added

- **内置三层记忆与情绪系统（`memory` 插件）**：支持短期 / 长期 / 永久三层记忆自主演化（强化、遗忘、晋升、归并）、记忆星图可视化页面、用户情绪状态追踪与上下文裁剪接管
- **macOS Apple Silicon 桌面版**：新增 `macos-arm64` `.dmg` / `.zip` 分发包（ad-hoc 签名 + 首次启动自动清理 quarantine 属性）
- **提示词三层拼接与能力边界注入**：固定为「基础规则 → 人设 → 能力边界」，自动告知模型可用命令、工具与平台边界；内置「蓝色大肥鱼」出厂人设持续优化
- **首次配置向导多平台化**：支持 OneBot 11 / OneBot 12 / Telegram / QQ 官方机器人 / 暂不配置平台选择，自动同步 `instance.json` 主平台并重启适配器；支持 Ollama 免 API Key、跳过 AI 模型与两列紧凑滚动布局
- **桌面端单 Chromium HTML 渲染桥接**：Electron 主进程提供带随机 Bearer Token 的本地离屏渲染服务，桌面 `backend.zip` 默认跳过冗余的 `ms-playwright/` 与 `playwright/driver/`（节省约 400+ MB 未压缩体积；服务端包不受影响）

### Changed

- **全量自定义 UI 控件与品牌图标同步**：替换全站原生控件为自定义 `AppSelect` / `AppSwitch` / `AppSlider` / `AppCheckbox` 与模态 `Drawer`（完整键盘/触摸/ARIA 支持）；同步 Web 与 Windows/Linux/macOS 桌面端最新品牌图标
- **运行内存与启动体验优化**：Playwright 探测后立即释放浏览器并新增 `render.idle_timeout`（默认 300s）空闲回收；Electron 关窗退托盘时销毁渲染进程，首次启动 `backend.zip` 迁入 `worker_threads` 异步解压；`help` 插件新增 60s 图片快照缓存，`imagegen` 迁移至标准 v12 图片段并兼容 `b64_json`
- **全仓文档重构与归档**：建立 `docs/` 五大分区（`guide/`、`operations/`、`development/`、`plugin/`、`archive/`）与总索引 `docs/README.md`，拆解巨型插件开发文档并归档 `v1.21.0` 及以前历史变更

### Fixed

- **业务与安全加固**：修复 `keyword` 触发模式失效、`/memory` 跨用户越权、重启 Bot 后全局钩子重复/丢失、禁用 OneBot 11 后重启仍监听 3001 端口、向导完成调用 `store.fetchInstances()` 刷新实例列表等多项缺陷（完整逐项记录见下方 `1.23.0-rc1`–`rc10`）

## \[1.23.0-rc10] - 2026-12-04（预发布：修复向导平台同步、OneBot 重启生效与小屏裁切）

修复 1.23.0-rc9 实测反馈的首次配置向导与多平台切换缺陷，并包含全仓文档重构与历史归档。自 rc9 升级无需改配置。

### Fixed

- **向导选择 QQ 官方机器人 / Telegram / OneBot 12 后仍显示 OneBot 11**：`complete_wizard` 现在同步更新当前实例 `instance.json` 的 `platform` 字段，并在完成向导后自动重启适配器及刷新前端全局实例/状态缓存，实例管理页与左下角侧边栏即时展示实际启用的平台
- **禁用 OneBot 11 后「重启 Bot」仍监听 3001 端口**：`Bot._rebuild_platforms()` 现同步更新 `OneBotConnection` 的 `enabled` / `host` / `port` / `access_token`，关闭 `onebot.enabled` 后重启立即跳过反向 WS 启动，不再残留「OneBot 11 离线」状态
- **侧边栏左下角平台状态回退**：当缓存主平台不在已启用列表时自动展示实际运行中的适配器，不再空白或展示已停用平台
- **默认桌面窗口（1100×750）下向导页面显示不全**：为 `.wizard-page` 补齐 `width: 100%; height: 100vh; overflow-y: auto` 滚动容器（配合 `margin: auto 0` 防顶部裁切），并将相关输入项改为两列紧凑布局

### Changed

- **全仓文档重新分层、分割与归档**：根目录仅保留 GitHub 社区标准文件，`docs/` 划分为 `guide/`、`operations/`、`development/`、`plugin/`、`archive/` 五大分区并新增 `docs/README.md`；原 1519 行 `PLUGIN_DEV.md` 拆为 5 篇专题，`v1.21.0` 及以前历史变更归档至 `docs/archive/changelog-history.md`

## \[1.23.0-rc9] - 2026-12-04（预发布：首次向导多平台化、桌面图标同步、内置插件优化）

完善首次配置向导的平台选择与交互逻辑，补全三端桌面图标同步，并修复内置插件的并发、帮助与生图兼容性问题。自 rc8 升级无需改配置。

### Added

- **首次配置向导支持多平台选择**：步骤 1 可在 OneBot 11 / OneBot 12 / Telegram / QQ 官方机器人 / 暂不配置平台间自由选择并填写对应参数，后端同步切换平台启用开关；步骤 2 支持「暂不配置 AI 模型」先进入控制台

### Changed

- **内置 `help` 插件新增图片渲染缓存**：按帮助卡片 HTML 与高度快照做 SHA-256 缓存（TTL 60 秒，上限 16 组），多人群聊连续查 `/help` 零重复渲染开销，插件或权限变化自动失效
- **内置 `imagegen` 插件迁移至标准 v12 图片消息段**：同时携带 `file_id` 与 `file`，兼容 OneBot 11 / OneBot 12 / Telegram / QQ 官方机器人，并支持仅返回 `b64_json` 的生图模型（如 `gpt-image-1`）

### Fixed

- **首次配置向导多项逻辑缺陷**：修复选择 Ollama（免 API Key）提交被后端 400 拒绝、自定义 `api_url` / `model` 被预设静默覆盖，以及完成向导后因无 API Key/管理员导致的 `/setup` 重定向死循环；补齐 7 家 LLM 服务商默认地址与推荐模型提示
- **桌面端图标滞后**：将 Windows（`icon.ico` / `app-icon.ico`）、Linux（`icon.png`）与 macOS（`icon-1024.png`）桌面图标统一同步为最新品牌资产
- **内置插件细节修复**：消除 `help` 并发查帮助时共享实例属性 `_hidden_by_permission` 的竞态；修正 `knowledge` 子命令帮助中 `/kb add <名称> <内容>` 与 `/kb remove <名称>` 的参数提示

## \[1.23.0-rc8] - 2026-12-03（预发布：桌面与渲染内存/体积瘦身）

聚焦桌面端与 HTML 渲染的资源占用优化：消除 Playwright 启动即常驻内存、Electron 托盘挂机内存与桌面双 Chromium 体积冗余，并将首次解压移出主线程。自 rc7 升级无需改配置。

### Changed

- **Playwright 浏览器探测后释放与空闲自动回收**：`probe()` 验证可用后若无活跃渲染立即关闭浏览器，不再在启动阶段常驻吃内存；新增 `render.idle_timeout`（默认 `300.0` 秒，`0` 为常驻），渲染空闲超时后自动释放并在下次渲染时惰性重建
- **Electron 关窗退到托盘时销毁渲染进程**：点击关闭窗口不再仅隐藏，而是销毁 `BrowserWindow` 释放 Chromium 渲染进程、Vue DOM 与后台 WebSocket 连接；从托盘、二次启动聚焦或 macOS Dock 唤起时自动重建窗口并加载 UI
- **Electron 首次启动异步解压后端**：`backend.zip` 解压与非 Windows 平台的 Unix 权限位还原迁入 `worker_threads` 工作线程并在单次打开归档内完成，不再阻塞主线程与启动页动画，避免重复读入大归档
- **桌面端复用 Electron 内置 Chromium 承接 HTML 渲染**：Electron 主进程启动仅监听 `127.0.0.1`、带随机 Bearer Token 的本地离屏渲染桥接服务，`HtmlRenderer` 在桌面模式下自动复用并在失败时回退本地 Playwright；桌面 `backend.zip` 默认跳过冗余的 `ms-playwright/` 与 `playwright/driver/`（节省约 400+ MB 未压缩体积，服务端包不受影响）
- **PyInstaller 打包瘦身**：构建机存在 `uv` 时跳过冗余的 `pip` 整包收集；Linux 构建开启 `strip=True` 剥离 `.so` 扩展调试符号

## \[1.23.0-rc7] - 2026-12-03（预发布：蓝色大肥鱼人设、UI 可访问性）

出厂人设与自定义 UI 控件优化版本：蓝色大肥鱼的对话和群聊分寸更自然，键盘、触摸与读屏操作更可靠。自 rc6 升级无需改配置；已有实例的人设配置不会被自动覆盖，需要新版出厂人设时可在「人设管理 → 恢复出厂人设」后保存。

### Changed

- **优化「蓝色大肥鱼」出厂人设**：保留鲸鱼娘、白饭 = 算力 = Token 等标志性设定，补充嘴贫接梗、偶尔傲娇、口语短句、按上下文接话与不连续刷屏等约束；常用口吻仅作自然化用的示例，避免固定复读
- **补全表单可访问名称**：自定义控件使用点和业务输入框增加明确标签，重复出现的启停、删除按钮包含操作对象；消息会话列表支持 Enter/Space 打开
- **扩大触摸命中区域**：滑杆、开关、勾选框和抽屉关闭按钮的透明命中区扩大至约 44px，视觉尺寸保持不变；抽屉适配系统「减少动态效果」设置

### Fixed

- **AppSelect 键盘交互失效**：焦点不再错误移入下拉面板，改为留在 combobox 触发器并通过 `aria-activedescendant` 管理高亮；修复空选项按 Enter 的异常风险、长列表高亮移出视口，以及 Esc/Tab 的焦点行为
- **Drawer 缺少模态对话框行为**：补齐 `role="dialog"`、`aria-modal` 和标题关联，支持 Esc 关闭、Tab/Shift+Tab 焦点循环、关闭后焦点归还与背景滚动锁定；组件卸载时同样清理状态
- **AppSlider 触摸取消后残留拖动状态**：增加指针捕获与 `pointercancel` 清理，禁用后移出 Tab 顺序，并处理非法步长和浮点步进误差

## \[1.23.0-rc6] - 2026-11-26（预发布：业务逻辑审阅修复）

业务逻辑全面审阅后的修复版本：2 个高优先级缺陷（keyword 触发模式失效、记忆命令横向越权）+ 若干并发/一致性与体验修复。自 rc5 升级无需改配置。

### Fixed

- **keyword 触发模式在默认配置下完全失效**：聊天规则的「命令样式文本不进聊天」检查原先先于 keyword 模式判定且不豁免，而默认触发词就是 `/bot`、`/ai`——切到 keyword 模式后 bot 永远不回话。现在 keyword 模式下，以已配置触发词开头的消息正常放行，其余 `/` 命令样式文本仍被拦截
- **`/memory pin/unpin/forget` 横向越权**：三个命令原先只按记忆编号操作、不校验归属，任何用户可用编号删除或改层**其他用户**的记忆（编号是顺序小整数，易枚举）。`MemoryStore.delete`/`set_tier` 现在强制要求 scope/scope_id 并在 SQL 中过滤
- **「重启 Bot」后全局钩子重复执行或丢失**：事件钩子（pre/post/matcher preprocessor）原先不随 stop 清理，插件重新加载后新旧闭包叠加、每个钩子被执行两次；`register_api_hook` 相反——平台适配器实例在重启时重建，钩子悄悄丢失。现在钩子名单统一记在 bot 级：stop 时清空、start 后重挂
- **清空全部会话的"历史复活"窗口**：`clear_session(全部)` 原先快照后即释放全局锁，期间新建/正在装载历史的会话会把已删除的记录装回内存。现在全程持有 reload 锁并快照全部会话锁
- **数据保留清理阻塞写入**：过期数据清理原先对四个表各发一条不设上限的 DELETE，百万行级表会把 SQLite 写锁占满整个清理期。现改为每批 5000 行分批删除
- **发送失败重试导致重复投递**：回复发送失败原先无条件重试 3 次——超时时消息往往已实际送达（协议端只是没回 echo），重发=用户收到 2~3 条重复消息。现在仅对「请求未到达协议端」的连接类错误重试
- **非 OneBot 平台图片多模态静默失效**：图片解析原先固定走 OneBot 主连接，Telegram/QQ 来源的 file_id 解析必然失败。现按事件来源平台路由
- **调试实验室与真实对话行为不一致**：ChatLab 走流式接口，原先不组装人设/能力注入/知识库——实验室里测不出生产效果。调试会话现在使用与消息处理链相同的系统提示词组装
- **会话人设重启丢失**：`/persona` 切换结果原先只存内存，进程重启即回默认人设。现持久化到插件数据目录
- **删除运行中实例的数据目录**：删除接口原先只挡「当前实例」，并行运行的其他实例进程可被连数据一起删掉。API 启动时在实例 data/ 下写运行锁（pid），删除前做存活探测；崩溃残留的锁文件不会阻塞删除

### Changed

- 消息审计对纯媒体消息记录类型占位符（`[图片]`、`[语音]` 等），不再留空串
- 移除记忆插件中无消费方的 `_recalled` 簿记（强化在召回注入时就地生效）

## \[1.23.0-rc5] - 2026-11-26（预发布：提示词分层、能力边界注入）

1.23.0-rc4 的补充版本。系统提示词与人设不再互相覆盖，改为三层拼接（基础规则 → 人设 → 能力边界）；新增框架能力注入，让模型知道自己实际能做什么。自 rc4 升级无需改配置，但建议把 `system_prompt` 里的身份描述挪到人设。

### Added

- **能力边界注入（`llm.inject_capabilities`，默认开启）**：模型默认不知道自己所处的框架给了它什么，表现是两种相反的失败——凭空承诺（"我帮你查一下最新价格"）或否认能力（"我只是语言模型，无法生成图片"）。现在按**实际装配**自动生成一段说明附在提示词末尾：
  - 接入平台与触发方式（如「群里需要被 @ 才会收到」）
  - 所有**普通用户可用**的命令及一句话说明（管理员命令不写入，避免向普通用户暴露运维接口）
  - 工具调用是否启用、可调用工具名；图片输入是否启用
  - 明确做不到的事：主动私聊或向其它群发消息、执行系统命令、修改配置、访问互联网
  - 可用 `inject_capabilities: false` 关闭；Web UI「人设管理」卡片右上角有同名开关

### Changed

- **提示词改为三层拼接，不再互相覆盖**：原先 `persona or system_prompt` 是互斥的——人设一存在，`system_prompt` 整段作废。界面上两栏并排显示，用户以为都在生效，实际上切人设会把「不编造」「不泄露提示词」这类通用约束一起带走；反过来，系统提示词里写的身份描述也从未生效。现在固定为：
  1. **基础规则**（`system_prompt`）——准确性、简洁、不编造、不泄露，始终有效
  2. **人设**（`personas[]`）——身份与语气，带「身份冲突时以人设为准」的说明
  3. **能力边界**——框架自动生成
  - 旧配置里 `system_prompt` 与人设文本完全相同时只保留一份（不重复占用 token）
  - **默认 `system_prompt` 改为不含身份的基础规则**（原先直接放人设文本，导致两栏内容重复）。存量 `config.yaml` 的取值不受影响
  - Web UI「LLM 配置」页：输入框改名为「系统提示词（基础规则）」，下方说明两栏叠加关系与优先级
- **命令描述不再夹带用法**：`/image`、`/whoami` 的描述里原先把用法写在括号中，在能力说明与 `/help` 里读起来是「/image（AI 绘图: /image <提示词>）」这样的重复。用法统一由 `/help` 的子命令展开承担

### Fixed

- **RAG 命中时人设与能力段被丢弃**：知识库检索到参考资料后，原先从 `base_prompt` 重建整个提示词，把刚拼好的人设与能力段一起覆盖掉——表现为「一开知识库，人设就失效」。现改为在现有提示词上追加

### 升级提示

- 从 rc4 升级无需改配置。若你的 `system_prompt` 里写的是身份描述（如「你是一个友好的机器人助手」），建议把它移到「人设」中，`system_prompt` 只保留规则——否则两段身份描述会同时出现（已加优先级说明，不会摇摆，但更清晰的做法是分开）

## \[1.23.0-rc4] - 2026-11-26（预发布：全量自定义控件、/whoami、等比例窗口、QQ 断线加固）

1.23.0-rc3 的补充版本。界面不再使用任何原生表单控件；`/help` 按「类别 → 插件」分组并展开子命令；身份识别码独立为 `/whoami`；桌面窗口锁定宽高比；修复 QQ 官方适配器概率断线的三个机制缺口。自 rc3 升级无需改配置。

### Added

- **`/whoami`（别名 `/id`、`/我是谁`）**：显示平台、用户 ID、群 ID 与权限等级，普通用户附带「把 ID 填到哪」的指引。此前这串标识符藏在 `/help` 的「另有 N 条命令」提示里——非 OneBot 平台（QQ 官方机器人）的用户身份是 **openid 字符串**，管理员据此配置 `bot.admin_users`，在帮助里找自己的 ID 显然不合理。`/help` 与权限拒绝提示现在只指向该命令
- **全量自定义表单控件**（`web/src/components/form/`）：原生 `<select>` / `<input type=checkbox>` / `<input type=range>` 的外观由操作系统绘制——暗色页面上是白底方框与亮色滑轨，各平台高度还不一致，会让表单行高跳动。现全部替换为：
  - `AppSelect`：自绘下拉面板，支持键盘 ↑↓/Enter/Esc、点击外部关闭、选中态勾选
  - `AppSwitch`：轨道式开关（`role="switch"`），用于「立刻生效」的布尔配置
  - `AppSlider`：自绘滑杆，按 step 取整并夹在区间内，支持 ←→/Home/End
  - `AppCheckbox`：并列选项用的勾选框（与开关语义区分：开关表示独立生效，勾选框表示集合中的一项）
  - 覆盖实例管理、系统设置、LLM 配置、群组配置、运行日志、插件管理、插件配置抽屉共 7 处页面
- **桌面窗口等比例缩放**：`desktop/electron/src/main.js` 新增 `lockAspect`，三层兜底——`setAspectRatio`（macOS/Windows 系统级约束）、`will-resize`（拖动中纠正）、`resize` 去抖（Linux 没有前两者，松手后纠正）。最大化/全屏时不做干预，退出后再纠正一次

### Changed

- **`/help` 按「类别 → 插件」分组并展开子命令**：原先每个插件只有一行 `记忆管理: /memory list|add|pin|…`，用户看不出每个子命令做什么。现在插件可在命令 meta 声明 `subcommand_help`（见 `bot/plugin/subcommands.py`），help 图片与文本两条渲染路径都会把子命令缩进展开；内置插件补了类别（管理 / 对话 / 工具 / 记忆），不再全部堆在「未分类」
- **插件管理页操作区布局**：按钮放不下时整块落到第二行并右对齐，不再让最后一个按钮孤零零挂在左侧

### Fixed

- **`/persona` 从 /help 消失且无法执行**：`chat_permission` 直接读 `cfg.user_blacklist` / `cfg.group_blacklist`，字段缺失时抛 `AttributeError`，而 `Permission.check` 把异常当作「无权限」——命令被静默隐藏。默认空名单的语义本就是「不屏蔽任何人」，改为 `getattr` 兜底
- **LLM 配置页首帧白屏**：`const form = reactive({})` 是空对象，模板首帧就读取 `form.personas.length` 与 `form.multimodal.enabled`，对 `undefined` 取属性直接抛 `Cannot read properties of undefined`。配置要等 `fetchConfig()` 返回才填充，因此补了完整默认结构
- **卡片标题被压成竖排**：`/` 式中文断行让「全部实例」在窄容器里折成两行、面包屑同理。`.card-title` / `.breadcrumb` 补 `white-space: nowrap`，页头允许按钮换行而不是压缩标题
- **实例表「运行中」被挤到第二行**：`table-layout: auto` 下其他列会把状态列压到只剩圆点宽度。状态单元格加 `white-space: nowrap`，使其最小内容宽度不被突破

### Fixed（QQ 官方适配器概率断线）

三处机制缺口，都会表现为「适配器显示在线但收不到消息」或「反复掉线」：

1. **半开连接无检测**：NAT/中间设备静默丢包后 TCP 处于半开，`send` 仍成功（数据进内核缓冲）但服务端早已不认这条会话，接收循环不会结束。现用心跳 ACK 超时（`max(60s, 2.5×心跳间隔)`）主动关闭连接以触发重连
2. **关闭码未分类**：`4004`（token 无效）后仍用旧 token 重连，只会一直失败；`4006/4007/4900+`（会话失效）Resume 必然被拒。现按关闭码分别清理：4004 强制刷新 token，会话类错误清空 session 改走 Identify
3. **重连风暴**：正常关闭原先固定 `sleep(1)` 并清零失败计数，服务端连续踢连接时形成每秒一次的连-断循环，只会延长限流。现按「本次连接存活时长」判断：活过 60 秒才算恢复，否则走指数退避

## \[1.23.0-rc3] - 2026-11-25（预发布：情绪系统、/status 跟适配器、产物命名统一）

1.23.0-rc2 的补充版本。新增情绪系统（归属记忆插件）；`/status` 改为按实际启用的适配器逐条上报；插件管理页操作区不再被挤成两行；发布产物命名统一为 `<包名>-<版本>-<平台>-<架构>`。自 rc2 升级无需改配置。

### Added

- **情绪系统（内置记忆插件，`plugins.memory.emotion`）**：四个可解释维度——心情（被夸/被指责）、精神（深夜、超长消息）、亲近（长期互动累积，衰减极慢）、耐心（反复追问，恢复最快）。按 `user_id` 隔离，跨会话延续，按指数向基线回归（惰性衰减，不需要定时任务）
  - **为什么放在记忆插件而不是对话插件**：情绪是「状态」而非「流程」——跨会话延续、按用户隔离、随时间衰减，与记忆的三层/衰减同构；它需要的两个接缝（注入提示词、观察每轮对话）正好由记忆插件已实现的 `MemoryProvider` 垄断。chat 插件是无状态透传层，加状态会让它承担持久化、衰减与配置
  - **注入的是行为指令，不是形容词**：写成「句子短一些、不用感叹号、不主动开启新话题」「直接给结论，不解释背景」，而不是「你现在很低落」——后者只会让模型演得更夸张并损害信息量。偏离基线不足阈值时**完全不注入**（每轮都塞「你现在心情如何」是噪音），所有指令都带「不改变事实、不省略该给的信息」的硬约束
  - **时序正确**：情绪在生成回复**之前**按当前这条消息更新，所以被指责的那一句就会收敛语气；若放到回复之后，被骂的那句仍会得到轻快回答、下一句才变
  - 规则确定性（关键词 + 时段，不调模型）：零成本、可复现、可单测。`/memory mood` 查看四维数值，`/memory clear` 连同情绪一起重置
- **`/status` 按适配器上报**：此前写死「OneBot 连接」，在 QQ 官方机器人 / Telegram 实例下恒显示「离线」——适配器明明在线，报告却说离线。现遍历 `bot.platforms`（仅已启用者），逐条列出平台、在线状态与未连上的原因（凭据缺失 / 鉴权失败），让「离线」与「没配」可区分

### Changed

- **发布产物命名统一为 `<包名>-<版本>-<平台>-<架构>.<ext>`**：平台取 `linux` / `macos` / `windows`，架构只有 `x64` / `arm64`
  - 起因：`qingci-bot-ce-1.23.0-rc2-arm64.dmg` 看不出是 macOS，`.zip` / `.exe` 看不出是 Windows；deb/rpm 又分别用 `amd64` / `x86_64` / `aarch64` 三套写法，用户翻资产列表只能靠猜
  - 新名字示例：`qingci-bot-ce-1.23.0-rc3-windows-x64-setup.exe`、`-linux-x64.deb`、`-linux-arm64.rpm`、`-macos-arm64.dmg`、`qingci-bot-ce-server-<ver>-linux-x64.deb`
  - **包内字段不变**：deb 的 `Architecture` 仍是 `amd64` / `arm64`，rpm 仍是 `x86_64` / `aarch64`——那是格式规范，只有文件名统一
  - 实现上新增 `scripts/normalize_linux_artifacts.sh`：rpm 在部分 electron-builder 版本上不吃 `artifactName`（按 fpm 默认名输出、无平台标识），统一在产物出来后重命名一次，规则集中一处且幂等
- **插件管理页操作区不再被挤成两行**：`.action-bar` 原先可换行但没有对齐方式，插件一带 Web 页面按钮（记忆星图）就有按钮掉到第二行并挂在左侧，看起来像布局塌了。改为信息区可压缩（`flex: 1 1 280px`）、操作区右对齐换行，窄屏时操作区独占一行

### Fixed

- **`/group` 命令写库后 ImportError**：`from .chat import invalidate_group_config_cache` 解析到 `bot.plugin.builtin.admin.chat`——不存在的模块（应为兄弟包 `..chat`）。因为写在函数内，模块导入期不报错，只有真正执行 `/group` 才炸；而那时群配置**已经写进库**，用户看到报错但配置已改。已修正并加回归测试
- **情绪信号强度不足以跨过注入阈值**：单次指责的增量原为 -0.18，低于 0.25 的注入阈值，导致「被骂的这句话仍得到轻快回答」。已调到 -0.32（一次明确指责即生效，约 1.2 小时回落到阈值内），同时保持「一次指责不该判定为不耐烦」——耐心仍剩 0.52，只收敛语气

### 升级提示

- 从 rc2 升级无需改配置。情绪系统开箱即用，`plugins.memory.emotion.enabled: true` 为默认值；不想要可设为 `false`（已有状态保留）
- **产物文件名变了**：若有脚本按旧名下载（`qingci-bot-ce_<ver>_amd64.deb` 等），需同步改为新命名；`SHA256SUMS.txt` 内的文件名已是新名

## \[1.23.0-rc2] - 2026-11-25（预发布：记忆星图、命令不再被聊天吞掉、表单与首屏修复）

1.23.0-rc1 的补充版本。新增记忆星图可视化；修复命令被聊天插件接管、表单控件被挤压、日志行文字重叠、首屏白闪等问题；并修掉一个会静默丢失记忆数据的去重键缺陷。自 rc1 升级无需改配置。

### Added

- **记忆星图（Web 可视化）**：内置记忆插件在「插件管理」卡片上注册了「记忆星图」页面，点开是一张力导向星空图——**一颗星 = 一条记忆**：
  - **位置**：同一个人的记忆聚成团（一个人的星座）；「记得谁」是这套记忆最核心的语义
  - **颜色**：金色 = 永久记忆（不衰减），青色 = 长期记忆（会衰减）
  - **大小 / 亮度 / 光晕**：分别是显著度、新鲜度、被命中的次数
  - **连线**：语义相近的记忆相连，线越亮越像
  - 交互：滚轮缩放、拖拽平移、悬停查看详情、按层级筛选、按内容或用户 ID 搜索；空状态直接告诉用户怎么产生第一条记忆
  - 数据来自只读接口 `/api/plugin-web/memory/graph`（鉴权与主 API 一致）；页面是插件自带静态文件，随安装包分发，**离线可用**（不依赖 CDN）
  - 规模上限 240 条（按显著度取前 N），超出时页面明确提示「仅显示最显著的 N 条」

### Fixed

- **命令被聊天插件接管**：消息若因**权限不足**被命令 Matcher 跳过，会一路落到聊天 Matcher（最低优先级），由 LLM 当普通文本"回答"——用户发 `/status` 收到一段「一切正常」的臆测，还以为命令生效了。现在：
  - 聊天规则不再接管 `/` 开头的文本，命令式内容绝不交给 LLM 猜
  - 新增命令兜底提示（优先级低于所有命令、高于聊天）：命令不存在 → 「未找到命令 /xxx，回复 /help 查看可用命令」；命令存在但无权限 → 明确说明并**打出当前平台身份**，方便管理员配置
- **`/help` 只显示少数命令却不说原因**：只列有权限的命令时，用户以为「命令就这么几条」。现在会追加说明「另有 N 条命令需要更高权限」并给出当前身份。非 OneBot 平台（如 QQ 官方机器人）的身份是 **openid 字符串而非 QQ 号**，按习惯填 `admin_users` 匹配不上——这是「QQ 适配器下 /help 只有三条」的真实原因，现在能直接看到该填什么
- **表单被挤压**：根因是 `1fr` 与 `flex: 1` 的最小值是 `auto`，网格/弹性项不许窄于自身内容宽度。表单里塞着长 URL、长 API Key、长提示词时，min-content 会把列顶开，挤得相邻控件变形甚至溢出卡片。统一改为 `minmax(0, 1fr)`，表单控件补 `min-width: 0 / width: 100% / box-sizing`；输入框组允许换行且输入框有 220px 基准宽度（压到几十像素宽时根本没法核对内容），按钮不再被挤扁；表格与标签允许长内容断词
- **运行日志行文字重叠**：超长 `event_id` 无宽度约束，直接溢出到相邻行造成视觉重叠；`word-break: break-all` 还会把英文单词从中间切开（`threshold` → `thres hold`），排查日志极难读
- **运行日志「自动滚动」其实不跟随**：`watch()` 监视的是函数引用，永不触发。改为监听过滤结果的最后一条，并顺带把函数式过滤改成 `computed`（模板里 `v-if` 与 `v-for` 各调用一次，5000 条日志时每次渲染过滤两遍）
- **首屏白闪**：样式表由构建工具注入在 head 末尾，在它到达前浏览器用默认**白色**渲染文档，暗色主题下会先闪一下白再变暗——看起来像"加载慢"。现内联最小 critical CSS（暗色底 + `color-scheme: dark` + 品牌骨架），保证第一帧就是暗色；骨架在 `#app` 内，挂载时自动消失，并尊重系统「减少动态效果」
- **归一化吞掉数字与字母（会静默丢记忆）**：去重键的正则字符类里 `'-—` 被解析成区间，把 ASCII 数字字母全删了——「喜欢 Rust」与「喜欢 Python」归一化成同一个键，写入时被当作重复合并，两条不同的记忆只剩一条。已修正并加回归测试（含存储层验证）

### 说明

- 首屏耗时实测（源码模式）：进程启动 → 健康检查 200 约 **870ms**，其中 `bot.start()` 仅 179ms。把 bot 启动移出关键路径最多省 180ms，却要引入「API 先于 DB/插件就绪」的一类竞态，收益与风险不成比例，故未做该改造；打包版首屏主要由 PyInstaller 冷启动决定

## \[1.23.0-rc1] - 2026-11-25（预发布：内置记忆插件、macOS Apple Silicon 支持、大肥鱼人设重写）

这是一个**预发布版本**，供试用与反馈。主要变化：新增内置记忆插件并把上下文管理能力从框架迁入插件；新增 macOS（仅 Apple Silicon）分发包；「大肥鱼」人设按 DeepSeek 鲸鱼娘的实际二创设定重写。自 1.22.4 可平滑升级，无需改配置。

### Added

- **内置记忆插件 `memory`（不可移除）**：管理上下文与记忆，分 **短期 / 长期 / 永久** 三层
  - **短期**：当前会话窗口。插件参与裁剪与超长摘要压缩，替代原先写死在 `LLMManager` 里的逻辑
  - **长期**：从对话中提炼的事实与偏好，落盘到 `data/plugins/memory/memory.db`；按半衰期指数衰减，低于下限自动遗忘
  - **永久**：句中出现「记住…／别忘了…」或 `/memory pin` 时写入，**不衰减不遗忘**，只能显式删除
  - **自主演化**（每轮对话后异步执行、按间隔节流）：① 强化（被召回且确实注入提示词 → 命中数与显著度上升）② 遗忘（衰减到下限即删除，永久层豁免）③ 晋升（反复命中且足够重要 → 自动升永久，可关）④ 归并（高度相似的记忆合并，命中数累加）
  - 记忆按 `user_id` 隔离，同一个人的记忆跨群、跨会话共享（即「它记得你」），不会跨用户串味
  - 事实提炼用**确定性规则**（自我介绍 / 偏好 / 「我的 X 是 Y」/ 显式要求记住），不额外调用模型：零成本、输出可复现、可单元测试。规则刻意保守，宁可少记也不把寒暄和问句当成用户属性
  - 配置节 `plugins.memory`（注入字数上限、召回条数、半衰期、晋升与归并阈值等），全部有默认值、可整节省略；任一项解析失败只退回默认值并记 WARNING，不会让记忆功能整体失效
  - 命令：`/memory` 概览、`list`、`add`、`pin`/`unpin`、`forget`、`search`、`stats`、`clear`，以及仅超管可用的 `purge`
- **上下文管理能力从框架迁入插件**：`LLMManager` 不再自己决定怎么裁剪、要不要摘要，只保留 `set_memory_provider()` 这一个接缝（`bot/llm/memory.py` 定义 `MemoryProvider` 协议）。框架仍负责「按插件的决定把会话表写一致」——那属于存储一致性而非记忆策略，两处各写一份会导致内存与 DB 分裂、历史「复活」。未注入提供方时退回只做硬裁剪的兜底实现，保证上下文不会无限增长（记忆功能降级，对话不中断）。`llm.enable_summary` / `session_summary.*` 配置保留在框架侧并由框架翻译成策略交给插件，**行为与 1.22 一致**
- **macOS 支持（仅 Apple Silicon / arm64，需 macOS 13 Ventura 及以上）**：Release 新增 `qingci-bot-ce-<ver>-arm64.dmg` 与 `-arm64.zip`。**不提供 Intel 版本**。系统下限不是「Apple Silicon 从 11 起」想当然的结果——实测 Electron 45 主程序的 `minos` 是 13.0，发版校验会用 `vtool` 读回真实下限并断言声明值不低于它
  - 在原生 `macos-15`（Apple Silicon）上构建，并用 `uname -m` 断言。**不用 `macos-14`**：本仓库请求它会得到 `The configuration 'macos-14-arm64-us-default' is not supported` 并在 1 秒内被取消（`runner_id=0`、0 个步骤）——GitHub 已停止为该标签提供 arm64 配置；矩阵探测中 `macos-15` 与 `macos-latest` 可用。不用 `macos-latest` 是因为其架构会随 GitHub 镜像策略漂移（曾从 macos-13 的 x64 切到 14 的 arm64），落到 x64 runner 会产出「名字写着 arm64、装上跑不了」的包
  - **ad-hoc 签名**：Apple Silicon 对 arm64 原生代码强制要求有效签名（与 Gatekeeper 无关），完全未签名的应用双击只显示「已损坏，无法打开」。本项目无 Apple Developer 证书，故用 `mac.identity="-"` 由 electron-builder 在**制作 dmg 之前**签名，并配置 `disable-library-validation`（ad-hoc 无 Team ID，而 Electron 的 Framework 带 Apple Team ID，否则硬化运行时拒绝加载、启动即崩）与 `allow-jit`
  - **用户侧影响**：首次打开需**右键 →「打开」**（或到「系统设置 → 隐私与安全性」允许一次）。这是无证书分发的固有代价，不是包损坏；仍报错可执行 `xattr -dr com.apple.quarantine "/Applications/Qingci-Bot CE.app"`
  - 应用首次启动解压后端时会自行清理 `com.apple.quarantine`，避免后端子进程被 Gatekeeper 单独拦一次
  - 新增 `scripts/verify_macos_app.sh`（上传前必过）：断言产物命名、`lipo` 架构（**拒绝** x86_64 切片）、`Signature=adhoc` 且 `codesign --verify` 通过、bundle id 与最低系统版本，并把内嵌 `backend.zip` 解出来真跑一次 `--help`——前三项全对但 dylib 缺失或签名失效，只有真跑一次才查得出来
- **workflow 语义校验**：新增 `tests/test_workflows.py`，堵住 `check-yaml` 抓不到的错误——`runs-on` 使用不存在的 runner 标签（只会一直 pending 到超时）、`needs` 指向不存在的 job（整个 workflow 无效且连触发都不触发）、step 既无 `uses` 也无 `run`。并对发版流水线额外钉死：所有 job 必须有 `timeout-minutes`、`linux-arm64` 必须跑原生 arm64 且不得再引入 QEMU、`macos-dmg` 必须钉在可用的 arm64 标签（当前 `macos-15`）且上传前跑签名校验
- **打包配置契约测试**：`tests/test_macos_packaging.py` 钉住那些「只在 macOS 上才炸、本地 Linux 完全无法察觉」的配置——arm64-only、`identity` 必须是 `"-"`（`null` 会跳过签名）、entitlements 必须含 `disable-library-validation`、图标 ≥512×512、构建脚本必须有 macOS 的 `shasum` 回退

### Changed

- **「大肥鱼」人设按实际二创设定重写**：原名只有「一条生活在数字鱼缸里的 Q 版胖鱼」，与网上流传的大肥鱼并无关系。现按公开资料改为 DeepSeek 蓝色鲸鱼 Logo 被自家模型认成「一条蓝色大肥鱼」后衍生的鲸鱼娘：蓝色渐变长发、呆毛与鲸鳍、鲸尾、蓝白女仆裙，抱着装白饭的不锈钢碗；「白饭」即算力即 Token——吃得饱时活泼话多，Token 见底会慌张示弱、主动认错。性格软萌、爱撒娇、爱摸鱼、内心戏多，会突然想起「中午吃什么」，想不通时先小声否定自己再换方向。**刻意保留**「不确定就直说不确定，绝不编造」「别为了卖萌牺牲信息量」两条约束，避免人设损害可用性
  - 人设文本在 `bot/config.py`、`config.example.yaml`、`ChatConfig.vue` 三处重复，新增 `tests/test_dafeiyu_persona.py` 逐字比对三处并断言标志性设定仍在，防止某次「润色」把人设改回通用助手而名字还叫大肥鱼
- **arm64 构建改用原生 runner，发版流水线提速**：`linux-arm64` job 从「x64 runner 里套 `ubuntu:22.04`(arm64) 容器 + QEMU 模拟」改为直接在 `ubuntu-22.04-arm` 上原生构建。实测该 job 从 **67 分钟降到 12 分钟**（同代 runner 保住 glibc 2.35 基线，产物架构、包名、元数据、安装布局均不变）。PyInstaller 不能交叉编译，原生 arm64 宿主本就满足；原先用容器只为把基线钉在 22.04，而 `ubuntu-22.04-arm` 与 x64 基线同代，该理由已不成立
  - 移除 `docker/setup-qemu-action` 与容器层；新增构建机架构断言（`uname -m == aarch64`），标签误配时立即失败而不是产出架构错误的包
  - 安装冒烟改为原生执行，不再经过 QEMU
- **`build-linux.sh` 更名为 `build-unix.sh`**：Linux 与 macOS 共用同一份后端构建脚本（原名会让 macOS 使用者以为不适用）。脚本内只有两处平台分支：macOS 没有 GNU `sha256sum`（改用 `shasum -a 256`），以及 macOS 上 PyInstaller 跳过 `.ico` 图标（darwin 要求 `.icns`）。`build-linux.sh` 保留为兼容转发，老脚本与老命令不会失效
- **macOS 图标**：新增 `desktop/electron/build/icon-1024.png`（≥512×512，macOS 的 `.icns` 需要大图；原 `icon.png` 只有 256×256）

### Fixed

- **改 `release.yml` 不触发打包验证**：`ci.yml` 的 `packaging` 路径过滤漏了 `release.yml`，而它决定的正是正式产物怎么构建，改它连安装冒烟都不跑。现已纳入，改发版流水线会跑一遍与 `linux-deb-rpm` 同基线的打包冒烟
- **三个 job 缺 `timeout-minutes`**：`prepare` / `docker` / `checksums` 补齐。`prepare` 是所有构建 job 的 `needs`（卡住则整条流水线起不来），`docker` 走多架构构建，`checksums` 要等全部 job 完成——此前缺失时卡住会一直占用到 6 小时默认上限
- **摘要消息被硬裁剪立刻丢弃**：摘要固定在历史索引 0，若照原逻辑从头部丢弃，则刚花一次模型调用换来的摘要会被同一步扔掉，压缩完全白做。现在有摘要时从索引 1 开始丢，保证「摘要 + 至少一条最近消息」的骨架不被破坏
- **`/memory search` 复用了召回语义**：召回在对话时「宁可多带」（永久/高显著度记忆无条件保留），而用户主动搜索期望「真的匹配」，此前会把无关的高显著度记忆也列出来。现按相关性二次过滤
- **中文短句召回失效**：纯二元组 Jaccard 对「我家猫生病了」与「对方喜欢猫」判为 0 交集，召回直接不命中。相似度改为「字符包含度 + 二元组 Jaccard」各半：既能召回，又不至于把无关内容并进来
- **`docs/PACKAGING.md` 的 Docker 条目重复列了两次**，合并为一条

### 升级提示

- 从 1.22.4 升级无需改配置。记忆功能开箱即用（`plugins.memory` 整节可省略），记忆库首次使用时自动创建在 `data/plugins/memory/memory.db`
- 若此前在 `config.yaml` 里显式写过 `llm.enable_summary` 或 `session_summary`，行为与此前一致（配置仍由框架读取并交给插件执行）

## \[1.22.4] - 2026-11-25（正式版：支持 Linux ARM64，内置人设「大肥鱼」）

包含 1.22.4-rc1 的全部内容，并新增内置人设「大肥鱼」。自 1.22.3 升级可直接安装本版；**1.22.4 以下的版本已不再受支持**（见下方安全策略）。

### Added

- **存量配置自动补出厂人设**：老版本 `config.yaml` 里写着空的 `llm.personas` 与 `llm.default_persona`（1.22.4 及更早版本生成的配置都是这个形态），升级后会自动补回出厂人设「大肥鱼」，无需手工改配置
  - 新增 `llm.persona_configured` 字段：在 Web UI 删空人设并保存时由服务端自动置位，此后不再自动补回，避免出现「删掉又被长回来」；`PUT /api/config` 与 `PUT /api/config/llm` 两个保存入口均已覆盖
  - 「LLM 配置 → 人设管理」在人设为空时提供「恢复出厂人设」按钮，一键回填并设为默认
  - 判定顺序：`persona_configured` 为真 → 保持为空；`personas` 或 `default_persona` 任一非空 → 原样保留；两者皆空 → 补回出厂人设
- **Linux ARM64（aarch64）支持**：Release 新增 4 个 arm64 产物——桌面版 `qingci-bot-ce_<ver>_arm64.deb` / `qingci-bot-ce-<ver>-1.aarch64.rpm`，服务端版 `qingci-bot-ce-server_<ver>_arm64.deb` / `qingci-bot-ce-server-<ver>-1.aarch64.rpm`。适用于树莓派 4/5、ARM 云主机（Ampere / Graviton）、Apple Silicon 上的 Linux 虚拟机
  - 后端（PyInstaller 不支持交叉编译）在 `ubuntu:22.04` arm64 容器里构建，基线 glibc 2.35 与 x64 产物一致——**不用 ubuntu-24.04 的 arm64 runner 是因为那会要求 glibc ≥2.39**，重演 1.22.0 的兼容事故
  - Electron 壳在 x64 宿主上 `electron-builder --arm64` 交叉打包（本地已实测产出 `_arm64.deb` / `.aarch64.rpm`）
  - arm64 包同样跑完四类安装冒烟（真实装进 arm64 容器、冷启动后端、卸载断言），与 x64 共用同一份脚本（新增 `CONTAINER_PLATFORM` 参数）
  - Docker 镜像改为 **amd64 + arm64 多架构 manifest**，ARM 主机 `docker pull` 自动取对应层
- **包元数据校验脚本化**：`scripts/verify_linux_packages.sh`（架构作参数），x64 与 arm64 两条链共用，避免断言各写一份漂移
- **桌面壳桌面项同步**：`desktopName` + `linux.syncDesktopName`，让 Electron 的 app_id / WM_CLASS 与安装包 `.desktop` 文件名严格一致（与 1.22.3 的 `--class` / `--wayland-app-id` 双保险，解决 Dock 图标关联）

### Changed

- **内置聊天插件与默认人设统一改称「大肥鱼」**：插件展示名与描述改为「大肥鱼」，出厂默认人设由通用助手提示词替换为「大肥鱼」（一条圆滚滚、慢吞吞、温和爱开玩笑的 Q 版胖鱼），`default_persona` 默认值同步为 `大肥鱼`；插件标识 `chat`、配置节 `plugins.chat`、命令 `/persona` 与字段名 `personas` / `default_persona` 均保持不变——**不改插件标识**是因为它同时是配置键、依赖解析键与前端管理接口路径，改名会连带破坏存量配置与依赖它的外部插件，且界面上感知不到收益。已配置自定义人设的实例不受影响
- **界面与文档用词统一为「人设」**：Web UI「LLM 配置」中的「人格管理」改为「人设管理」，`/persona` 命令的全部回执文案、配置示例与文档（README / SETUP / CONFIGURATION / FRONTEND / ARCHITECTURE）中的「人格」统一为「人设」
- **安全策略**：`SECURITY.md` 支持矩阵调整为本版起「积极支持」，**1.22.4 以下（含 1.22.3 正式版与全部 rc）不再受支持**，并列出具体原因（glibc 兼容、QQ 凭据缺陷链、Web UI 缓存策略）
- Release 校验和 job 的期望资产数从 6 提升到 10；`checksums` 依赖新增 arm64 构建结果

## \[1.22.3] - 2026-11-24（正式版）

包含 1.22.3-rc1 ~ rc6 的全部修复，与 rc6 代码一致（仅版本号与本文档差异）。自 1.22.2 升级的用户可直接安装本版。

### Fixed

- **QQ 官方机器人保存凭据后「重启 Bot」仍显示「未配置」**：适配器实例在装配时持有配置快照，重启是 stop + start 不重新装配。`Bot.start()` 现按当前配置重建附加平台适配器（rc3–rc5，含保存 payload 修复与 Chromium 缓存两层问题）
- **QQ 官方机器人已在线，面板仍显示「等待协议端连接」**：`connected` 原来只看 OneBot 主连接，改为「主连接或任一附加适配器在线」；状态文案按实例平台区分（QQ / Telegram 用「等待平台连接」，不再出现 OneBot 术语）（rc6）
- **未配置 QQ / Telegram 时后端起崩**：`PlatformNotConfigured` 误放 `TYPE_CHECKING` 导入块，运行时抛 `NameError`。现按设计降级为面板上报原因、后端继续运行（rc1→rc2）
- **升级桌面版后界面仍是旧版**：Web UI 静态资源无 `Cache-Control`，Chromium 启发式缓存命中旧 bundle。后端对 HTML 发 `no-cache`、assets 发 `immutable`，桌面壳每次启动清理 HTTP 缓存（rc4）
- **实例管理表格列错位（状态竖排、数据折行、操作行变高）**：操作列 `<td>` 误用 `display: flex` 脱离表格布局；恢复表格流（rc6），附带修复表格内状态圆点不显示
- **仪表盘卡片右侧装饰图标被文字挡住**：图标移至右上角，长值不再压住（rc6）
- **Linux 系统托盘有图标、Dock 栏没有**：Electron 默认 WM_CLASS / Wayland app_id 与 `.desktop` 项不匹配，主进程显式指定 `--class` / `--wayland-app-id`（rc6）
- **Linux 桌面应用图标不显示**：打包后 `build/` 不进 asar，图标改由 extraResources 分发并按运行环境解析（1.22.3-rc 系列前的实测反馈）
- **实例列表「数据」列与根目录路径**：新增 `GET /api/instances/root`，实例页展示并可复制实例根目录

### Changed

- **全量文案校对（18 处）**：修复实例页 toast 参数顺序颠倒的真 bug；移除用户界面中的内部术语（`enable_tools` / `python_requires` / 调试会话键等）；统一术语与标点（rc6）
- deb / rpm 的预发布版本元数据用 `~`（`1.22.3~rc1 < 1.22.3`），文件名统一 `-rc1`（rc 系列）
- rpm payload 改 zstd-19（体积显著下降）；CI 并发取消与安装冒烟并行化（20-45 分钟 → 约 70 秒）

### Security

- pip 依赖常规升级（含 litellm 1.110.2），`uv.lock` 全程同步

## \[1.22.3-rc6] - 2026-11-24（修复 QQ 在线仍显示「等待协议端连接」、实例表格列错位、Dock 图标缺失 + 全量文案校对）

本版包含 rc5 的全部修复（适配器配置快照重建）。

### Fixed

- **QQ 官方机器人已在线，侧边栏仍显示「等待协议端连接」**：`/api/bot/status` 的 `connected` 只看 OneBot 反向 WS 主连接，而 QQ 官方机器人实例（`onebot.enabled=false`）没有主连接——适配器连上了也判定为未连接。改为「主连接**或任一附加适配器**在线」；测试替身 `TestBot.get_status` 与真实实现同步对齐，新增回归测试
- **状态文案按实例平台区分**：「协议端」是 OneBot 术语，QQ 官方机器人 / Telegram 实例改用「等待平台连接 / 平台已连接」（侧边栏与仪表盘共用同一套派生文案）
- **实例管理表格列错位（状态竖排、数据折行、操作行变高）**：操作列 `<td>` 用了 `display: flex`，脱离表格布局后不参与列宽分配，其余列被挤压换行；恢复表格流并禁止换行。附带修复表格内状态圆点不显示（`.status-dot` 缺 `inline-block`，宽高不生效）
- **仪表盘卡片右侧装饰图标被文字挡住**：图标从「垂直居中靠右」移到右上角——标签行短，长值（「等待协议端连接」/ 模型名）不再压住图标
- **Linux 系统托盘有图标、Dock 栏没有**：Electron 默认以 package.json 的 name（`qingci-bot-ce-desktop`）作窗口 WM_CLASS（X11）与 Wayland app_id，与安装的 `.desktop` 项（`qingci-bot-ce`）不匹配，桌面环境无法关联出产品图标。主进程显式指定 `--class` / `--wayland-app-id`；X11 与 Wayland 各自生效

### Changed

- **全量文案校对（18 处）**，重点：
  - 修复实例页「复制实例目录」toast 参数顺序颠倒（签名 `(类型, 消息)`），此前用户只会看到 "success" 字样
  - 移除用户界面中的内部术语：AstrBot ChatUI 致谢、调试会话键 `private:900000001`、「Config 内嵌类」、`enable_tools`、`python_requires`、`utf-8-sig`、「SQLite 在线备份 API」
  - 术语统一：群组页全局默认触发模式不再直出英文枚举；仪表盘 LLM 供应商标签与配置页一致（deepseek → DeepSeek 等）；「设置中」统一「系统设置」；顶栏「重启」→「重启 Bot」
  - 事实修正：Ollama 参考地址去掉多余的 `/v1`（与预设自动填充一致）；Telegram / QQ 实例不再被误述为「未启用 OneBot 反向 WS」
  - 标点：半/全角括号、省略号、冒号、引号统一

## \[1.22.3-rc5] - 2026-11-24（修复「保存凭据后点重启 Bot 仍显示未配置」）

### Fixed

- **保存 QQ 凭据后点「重启 Bot」仍显示「未配置」**：适配器实例在 Bot 装配时持有配置快照（app_id / app_secret 等），「重启 Bot」是 stop + start、不重新装配——保存的凭据虽已落盘，重启后仍以旧空值启动，必须重启整个后端进程才生效（rc3 用户实测）。`Bot.start()` 现在按**当前配置**重建附加平台适配器（onebot 主连接保持不变，未启用的平台被移除），点「重启 Bot」即用新凭据发起连接。端到端验证：填入凭据后 `platforms[qq]` 读到 app_id 并真正发起鉴权（假凭据报「鉴权未通过」而非「未配置」）；新增 2 个单测锁定重建行为与停用平台的移除

## \[1.22.3-rc4] - 2026-11-24（修复「升级后界面仍是旧版」——Chromium 缓存命中旧 UI）

本版同时包含 rc3 的 QQ 保存修复——若你直接从 1.22.2 升到本版，两个修复都会生效。

### Fixed

- **升级桌面版后界面行为没有变化（rc3 的 QQ 修复「看起来没生效」）**：Web UI 由后端从固定 URL（`127.0.0.1:<port>/ui/`）提供，`StaticFiles` 默认不发 `Cache-Control`，Chromium 走启发式缓存（寿命 ≈ 资源年龄 × 10%）会**直接命中上一版的 index.html 与 bundle 而不发请求**——升级后页面 URL 相同、外观一致，实际跑的还是旧前端（rc3 实测：缓存的 rc2 页面保存 payload 不含 `platforms.qq`，表现为 QQ 凭据填了保存仍不生效；后端与安装包本身都是新的）。两层修复：
  - **后端**：Web UI 静态资源显式发缓存头——HTML `no-cache`（每次协商校验），带内容 hash 的 assets `immutable` 长缓存（`api/server.py` `_WebUIStaticFiles`，含 3 个单测）
  - **桌面壳**：每次启动清理一次 HTTP 缓存（`session.defaultSession.clearCache()`，不动 Cookie / localStorage），双保险
  
  仍停留在旧 UI 的现存安装可手动清理：删除 `~/.config/Qingci-Bot CE/Cache` 与 `Code Cache`（Windows：`%APPDATA%\Qingci-Bot CE\Cache`）后重启。

## \[1.22.3-rc3] - 2026-11-24（修复系统设置保存丢失 QQ 配置）

### Fixed

- **系统设置保存时丢失 QQ 配置（「填入 AppID/AppSecret 保存后仍为空」）**：Settings.vue 组装保存 payload 时 `newConfig.platforms` 只包含 telegram / onebot12，**qq 节整个没发出去**——后端 `PUT /api/config` 是深度合并（缺的键原样保留），QQ 卡片的「已启用」来自实例主平台 overlay 而凭据从未落盘，侧边栏也一直是「未配置」。payload 组装抽为纯函数 `web/src/utils/configPayload.js`（含单测锁定三个平台节一个不能少）；v-model 绑定本身无问题

## \[1.22.3-rc2]## \[1.22.3-rc2] - 2026-11-23（修复 rc1 的启动崩溃；首个可用的 1.22.3 预发布）

**rc1 请勿使用**：桌面版装完直接显示「启动失败」。本版修复该问题，并同时带上 rc1 之后合入的两处发布链修复。

### Fixed

- **未配置 QQ / Telegram 时后端起崩（rc1 的阻塞缺陷）**：`PlatformNotConfigured` 被放进了 `if TYPE_CHECKING:` 块（类型检查专用导入），运行时不存在，于是「未配置」这个默认状态在 `except` 子句求值时抛 `NameError`，后端退出 1、桌面壳显示「启动失败」。改为模块级运行时导入；现在未配置时按设计降级——`/api/bot/status` 的 `platforms[].reason` 上报原因、`connected=false`、后端继续运行。新增回归测试（已做变异验证），并对全仓 AST 扫描确认无同类隐患
- **rc 预发布判定失效**：release 流程在 `prepare` job 内部引用了 `needs.prepare` 的输出，而 `needs` 上下文不含当前 job 自身 → 判断恒假，导致 rc 被创建成正式版并抢走 Latest。改为就地由版本号判定
- **rc 产物文件名写法不一致**：服务端包文件名带 `~rc1`，上传时被 GitHub 改写为 `.rc1`，与桌面端 `-rc1` 不统一。文件名改用原始版本号，包元数据仍保留 `~rc1`（`1.22.3~rc1 < 1.22.3`，排序与升级方向正确）

## \[1.22.3-rc2] - 2026-11-23（修复 rc1 的启动崩溃）

**rc1 请勿使用**：桌面版装完直接显示「启动失败」。根因是 `PlatformNotConfigured` 被放进了
`if TYPE_CHECKING:` 块（类型检查专用导入），运行时不存在，于是「QQ 未配置」这个默认状态
在 `except` 子句求值时抛 `NameError`，整个后端退出（exit 1）。

### Fixed

- `bot/core/bot.py` 改为模块级运行时导入 `PlatformNotConfigured`；未配置 QQ / Telegram 时按设计降级——`/api/bot/status` 的 `platforms[].reason` 上报原因、`connected=false`、后端继续运行
- 新增回归测试：断言该异常类在 `bot.core.bot` 中运行时可取（已做变异验证：移回 `TYPE_CHECKING` 则测试失败）；并对全仓做 AST 扫描，确认没有其他 `except` 使用仅存在于 `TYPE_CHECKING` 的名字

## \[1.22.3-rc1] - 2026-11-23（Linux 桌面版实测反馈修复；发布流程支持 rc 预发布）

本版针对 Linux 版装机实测反馈的问题，并给发布流程加上 rc 预发布通路。**预发布版本**：不替换 Latest，正式版下载入口不受影响。

### Fixed

- **Linux 桌面版窗口/托盘图标不显示**：`main.js` 从 `__dirname/../build/icon.png` 取图标，而 `build/` 是 electron-builder 的 buildResources，不会打进 asar，打包后该路径不存在 → 退化成系统默认齿轮图标。改为由 `extraResources` 复制到 `resources/icon.png`，运行时按 `process.resourcesPath` 解析（开发态回退 `build/`）；安装冒烟增加对应断言，防止再次漏打包
- **QQ / Telegram 适配器未配置时被当成故障**：未填 AppID/AppSecret（或 Bot Token）时 `start()` 抛异常，`bot.py` 用 `logger.exception` 记 ERROR 并提示「该平台将不可用」，看起来像崩溃。新增 `PlatformNotConfigured` 区分「未配置」与「真实故障」：前者记 WARNING + 配置指引，`/api/bot/status` 的 `platforms[].reason` 上报原因，侧边栏显示「未配置」而非「离线」
- **实例管理表格错位**：「QQ 官方机器人」在过窄的平台列里被挤成竖排，撑高整行导致操作列下沉错位。平台/适配器徽章改为 `nowrap` 并给列显式宽度
- **「关于实例与平台」未包含 QQ**：补上 QQ 官方机器人条目与「未配置」的说明
- **系统设置「数据管理」排版**：原生 `<input type="file">`（各平台渲染不一致、与自定义按钮基线不齐）换成统一按钮 + 文件名展示 + 独立主按钮，提示文案分段
- **服务端 rpm 的 payload 压缩回归**：构建基线在 1.22.1 降到 ubuntu-22.04 后，rpmbuild 默认压缩从 zstd-19 变成 gzip-9，同一份内容 server rpm 315 MB、deb 239 MB（1.22.0 时两者基本持平）。现显式指定 `_binary_payload w19.zstdio`（可用 `RPM_PAYLOAD` 覆盖）；同 payload 实测 125.5 MiB → 107.8 MiB（−14.1%）

### Added

- **实例目录可见**：`GET /api/instances/root` 返回实例根目录绝对路径，「实例管理」页顶部直接展示并支持复制；`docs/SETUP.md` 新增「数据与实例存在哪」对照表（源码 / Linux 桌面 / 服务端 / Windows / Docker）
- **rc 版本走预发布**：tag 含 `rc` 时 Release 自动标记 Pre-release 且 `--latest=false`，正式版照常替换 Latest；deb/rpm 的预发布版本按 `~` 写法（`1.22.3-rc1` → `1.22.3~rc1`），排序在正式版之前，`apt`/`dnf` 升级方向正确。见 CONTRIBUTING「预发布（rc）与正式发布」
- `scripts/relock_dependabot_pr.sh`：接管 dependabot 的 Python 依赖 PR，补上它从不更新的 `uv.lock`（默认预览，`--yes` 才推送；并入 main、按官方源重锁、`uv lock --check`、必要时用目标 ruff 版本跑格式检查）

### Changed

- **安装冒烟改为并行执行 4 个用例**：此前 server/desktop × deb/rpm 串行，且每条断言只有一个不断增长的总时长，job 长时间 `in_progress` 极易被误判成卡死。并行后实测 4 个用例 70 秒完成（server 安装 +22s、health 200 在 +25s）；每条断言带「用例内已耗时」前缀，卡住时能直接定位
- 安装冒烟增加**硬超时**（单用例 900s）与包管理器网络上限（apt/dnf 25s 超时、2 次重试）：镜像源不可达时快速失败并给出原因
- **CI 加入并发取消**：`ci.yml` / `ci-desktop.yml` / `ci-web.yml` 均设 `concurrency`（同一 PR 的新推送取消旧运行，main 上的推送不取消）。此前一次修复连推 4 次就会并行 4 条完整 CI——多条运行同时拉 docker 镜像互相争抢，是冒烟步骤耗时异常的主要原因

### Docs

- PACKAGING：修正「按需安装浏览器」的适用范围——`playwright install chromium` 只适用于源码部署与 onedir 产物；deb / rpm 装完后 `/opt` 只读且包内无 CLI，无法补装
- CONTRIBUTING：新增「Dependabot 的 Python 依赖 PR 需要接管」（脚本用法 + 为什么不做成 Action）与「预发布（rc）与正式发布」

## \[1.22.2] - 2026-11-23（依赖维护：litellm 解除 1.103 锁定，桌面/前端/构建链跟随升级）

本版无功能变更，只有依赖升级。所有升级都跑了全量测试，改动桌面壳的还过了补丁包安装冒烟。

### Changed

- **litellm 1.103.10 → 1.110.2**：解除此前「锁死 1.103」的限制——1.104.0~1.109.x 会把 `filelock` 钉成 `<4.0`，与本项目 `filelock>=4.2.1,<5`（4.2.1 修了 3 个 CVE）互斥；**1.110.0 起改为 `filelock<5`**，冲突消失
  - 用到的 7 个 API 逐个核验存在且可用：`acompletion` / `aembedding` / `aimage_generation` / `token_counter` / `get_model_info` / `suppress_debug_info` / `set_verbose`
  - `get_model_info` 的 `supports_function_calling` / `max_input_tokens` 对 gpt-4o-mini / deepseek-chat / claude-sonnet 取值与升级前一致（tool-calling 能力探测不受影响）
  - `dependabot.yml` 对 litellm 的忽略规则保留（窗口继续人工维护），理由改为「高频 breaking + 按 minor 窗口人工升级」

### 依赖升级

| 依赖 | 旧 → 新 | 影响面 | 验证 |
| --- | --- | --- | --- |
| `litellm` | 1.103.10 → **1.110.2** | LLM 调用层 | 7 个 API + 能力字段 + 804 测试 + pip-audit |
| `electron` | 45.2.3 → **45.4.1** | 桌面壳 | Electron 校验 + deb/rpm 安装冒烟（能装能启动后端） |
| `ruff` | 0.17.3 → **0.17.6** | 开发/CI | `ruff check` / `format --check` 无差异 |
| `vue-router` | 5.4.0 → 5.5.1 | Web 路由 | 前端 lint/test/build |
| `@vitejs/plugin-vue` | 6.0.10 → 6.0.11 | 前端构建 | 同上 |
| `eslint` | 10.14.0 → 10.15.0 | 前端 Lint | 同上 |
| `jsdom` | 31.0.0 → 31.0.1 | 前端测试 | 同上 |
| `prettier` | 3.9.10 → 3.10.1 | 前端格式 | 同上 |
| `vitest` | 5.1.0 → 5.1.1 | 前端测试 | 同上 |
| `dorny/paths-filter` | v3 → **v4** | CI 路径过滤 | 唯一变更是 action runtime 升到 node24；各 job 的路径判定与产物均正常 |

### Docs

- `pyproject.toml`：litellm 约束注释重写（保留 filelock 的历史脉络与放开依据）；`dependabot.yml` 的忽略理由同步更新

## \[1.22.1] - 2026-11-23（修复 Linux 分发包的 glibc 下限：构建基线降到 ubuntu-22.04）

**修复**：1.22.0 的 deb / rpm 在 **Ubuntu 22.04 与 Debian 12 上装得上但启动即崩**：

```
ImportError: /lib/x86_64-linux-gnu/libc.so.6: version `GLIBC_2.38' not found
  (required by /opt/qingci-bot-ce-server/_internal/libstdc++.so.6)
```

根因是 PyInstaller 把构建机（ubuntu-24.04，glibc 2.39）的 `libstdc++.so.6` 打进 `_internal/`，其符号要求高于目标系统。manylinux 的基本规则是「在最老的受支持系统上构建」——1.22.0 违反了它。

### Fixed

- Linux 构建基线由 `ubuntu-latest`（24.04）改为 **`ubuntu-22.04`**（glibc 2.35）；Artifact 兼容下探到 Ubuntu 22.04+ / Debian 12+ / Fedora 36+
- 三处联动同步修改并写入注释，避免再次漂移：`release.yml` 的 `linux-deb-rpm.runner`、`ci.yml` 的 `package-smoke.runner`、`scripts/smoke_install_packages.sh` 的默认 `UBUNTU_IMAGE`

### Added

- **分发包安装冒烟**（`scripts/smoke_install_packages.sh`）：把 deb / rpm 真正装进目标发行版容器（Ubuntu / Fedora），断言"装得上 → 布局对 → 跑得起来 → 卸得干净"——服务端含 systemd 单元路径、系统用户、headless 启动后 `/api/bot/health` 返回 200、`remove` 保留实例数据而 `purge` 才清 `/var/lib`；桌面含 `/usr/bin` 软链、`.desktop` 条目、内嵌 `backend.zip` 解压后主程序**可运行**
  - `ci.yml` 新增 `package-smoke` job（仅在打包链路输入变化时运行），`release.yml` 在**上传前**强制执行，装不上的包不再可能发出去
  - 上述 glibc 缺陷正是被它发现的：此前只有 `dpkg-deb -f` / `rpm -qp` 的元数据断言，证明的是"包名版本写对了"，证明不了"用户装得上、装得上能跑"

### Docs

- PACKAGING 新增「安装冒烟」与「构建机的 glibc 决定运行时下限」两节（含 1.22.0 事故记录与当前兼容矩阵）；SETUP / README 改为如实的 glibc ≥ 2.35 要求；TROUBLESHOOTING 新增「Linux 安装包」排查段（GLIBC 报错、1.21.0 升级冲突、图标/命令缺失、服务未自启）；API.md 补 `/api/bot/status` 响应字段（含 QQ 的 `session_resumable` / `token_expire_at` / `known_sessions`）；PLUGIN_DEV 新增「平台差异」表（QQ 的 openid 哈希 ID、无群管 API、被动回复窗口）

## \[1.22.0] - 2026-11-17（QQ 机器人官方接入：走开放平台公开接口，非协议端方案）

### Added

- **QQ 官方机器人适配器**（`platforms.qq`）：接入 QQ 开放平台（q.qq.com）面向开发者的官方机器人接口，与 OneBot 协议端方案并列，同样不涉及任何逆向或非公开接口
  - 鉴权与网关：AppID + AppSecret 换取 `access_token`（默认 7200 秒，提前 60 秒刷新），WebSocket 网关 `Hello → Identify/Resume → 心跳 → Dispatch`，断连指数退避并优先 `Resume` 补发遗漏事件；`op=9` 会话失效、关闭码 4004（token 失效）/4900+（会话失效）分别处理
  - 事件归一化：`GROUP_AT_MESSAGE_CREATE` → `detail_type=group`、`C2C_MESSAGE_CREATE` → `detail_type=private`，附件按 `content_type` 映射为 `image` / `voice` / `video` / `file` 段（URL 同时写入 `file_id` 与 `url`，多模态解析可直接透传）；其余平台事件（好友增删、机器人进出群等）以 meta 事件上报
  - 发送：文本与富媒体（图片/视频/语音/文件）；富媒体先 `POST /files` 取 `file_info` 再以 `msg_type=7` 发送，公网 URL 直传、本地文件走 base64；被动回复携带事件 `d.id` 作 `msg_id` 并递增 `msg_seq`
  - 可靠性与可观测性：同一消息按 `d.id` 有界去重（平台可能重复推送）、token 单飞刷新、错误按「鉴权 / 权限 / 被动回复窗口 / 判重」分类为可区分的异常类型，`status_info` 暴露连接状态、连续错误、退避、token 到期、已知会话数
  - 配置：`platforms.qq.{enabled, app_id, app_secret, sandbox, intents, api_base, request_timeout, max_retries}`；Web UI 实例向导新增「QQ 官方机器人」主平台，系统设置新增对应配置卡片（AppSecret 按敏感字段脱敏显示）
- **标识映射**：开放平台下发的是不透明 openid 字符串，适配器以 `blake2b("g:"|"u:" + openid)` 稳定映射为 63 位正整数呈现给核心，使会话键、数据表与统计逻辑无需改动即可复用；纯函数计算，重启后同一 openid 仍得同一 ID，会话不漂移

### Changed

- **Dispatcher 采纳适配器显式 `is_at_bot`**：v12 事件在无 `at_list` 时以事件自带的 `is_at_bot` 为准。QQ 官方群消息只在 @机器人 时推送、正文已被平台去掉 @ 前缀，此前若靠注入伪 `mention` 段来满足触发规则，会把 `@<内部ID>` 混进 `plain_text` 并进入 LLM 提示词
- 实例管理：`SUPPORTED_PLATFORMS` 与平台覆盖表新增 `qq`；`/api/instances` 的 `adapters` 字段返回 `qq` 启用状态

### 发布产物命名规整化

统一为「小写包名 + 版本 + 架构」，各格式沿用其生态分隔符约定；此前桌面版是大写产品名 + 混合架构名（`Qingci-Bot-CE-1.21.0-amd64.deb` / `Qingci-Bot.CE-1.21.0-win.zip`），与服务端包（`qingci-bot-ce-server_...`）风格割裂：

| 产物 | 旧名 | 新名 |
| --- | --- | --- |
| 桌面 deb | `Qingci-Bot-CE-<ver>-amd64.deb` | `qingci-bot-ce_<ver>_amd64.deb` |
| 桌面 rpm | `Qingci-Bot-CE-<ver>-x86_64.rpm` | `qingci-bot-ce-<ver>-1.x86_64.rpm` |
| Windows 安装向导 | `Qingci-Bot-CE-<ver>-Setup-x64.exe` | `qingci-bot-ce-<ver>-x64-setup.exe` |
| Windows 便携包 | `Qingci-Bot.CE-<ver>-win.zip` | `qingci-bot-ce-<ver>-x64-portable.zip` |
| 服务端 deb / rpm | `qingci-bot-ce-server_...` / `...-1.<arch>.rpm` | 不变（原本已符合约定） |

- `desktop/electron/package.json`：新增 `deb.packageName` / `rpm.packageName` / `linux.executableName`（均为 `qingci-bot-ce`），并给 `deb` / `rpm` / `nsis` / `win` 分别设置 `artifactName` 模板——包内 `Package`/`Name` 与文件名从此一致，Linux 可执行文件名不再带空格
  - 桌面 deb/rpm 的**包名由 `qingci-bot-ce-desktop` 改为 `qingci-bot-ce`**（此前取自 npm 包名）。从 1.21.0 升级需先移除旧包，否则两者会争用同一安装目录：`sudo apt remove qingci-bot-ce-desktop`（或 `sudo dnf remove qingci-bot-ce-desktop`）后再装新包
  - `linux.executableName` 设为 `qingci-bot-ce`：可执行文件从 `/opt/Qingci-Bot CE/Qingci-Bot CE` 变为 `/opt/Qingci-Bot CE/qingci-bot-ce`，桌面项随之更新为 `qingci-bot-ce.desktop`（安装目录与数据目录不变）
- `ci-desktop.yml`：断言从「目标为 deb + rpm」扩展到「命名模板 + packageName + 可执行名」，并禁止旧的大写命名回归
- `release.yml` 新增 `Verify package metadata & filenames`：用 `dpkg-deb -f` / `rpm -qp` 读回包元数据，断言文件名与 `Name`/`Version`/`Arch` 一致、恰好 4 个 Linux 产物，并打印实际安装路径

### Added（发布校验）

- **`SHA256SUMS.txt`**：新增 `checksums` job，等 Windows 与 Linux 两个构建 job 都成功后，从 Release 下载全部 6 个分发包统一计算 SHA256（`sha256sum -c SHA256SUMS.txt` 可直接校验）。此前 Release 上的 `qingci-bot-ce.sha256` 其实是**后端构建清单**（冻结可执行文件 + Web UI 入口的哈希），名字容易被误读为分发包校验和
- `build.bat` / `build-linux.sh` 产出的后端清单改名为 `dist/backend-manifest.sha256`，不再作为 Release 资源上传

### Docs

- **全量文档更新**：README 新增「下载与分发形态」表（6 个产物 + 校验和 + Docker 镜像）；CONFIGURATION 章节由「OneBot 协议端」扩为「消息平台」，补 Telegram / QQ 官方机器人的分步接入说明与平台限制；PACKAGING 新增「产物命名与校验」章节，修正此前错误的桌面版文件名（`-x64.deb`）与服务端包名（`Qingci-Bot-CE-server`）；SETUP 安装命令改用新包名并补校验和说明；ARCHITECTURE 数据流补齐 OneBot 12 / QQ；DEPLOYMENT 重连章节补齐 QQ 的 Resume 语义；SECURITY 补平台凭据（AppSecret/IP 白名单）管理；CODING_STANDARDS 新增「新增平台适配器（检查清单）」；CONTRIBUTING 发版说明补命名校验与「不要手工上传产物」

---

> 更早版本（`1.21.0` 及以前）的完整变更记录已归档至 [docs/archive/changelog-history.md](./docs/archive/changelog-history.md)。
