# 配置参考

> 本文档涵盖 LLM、内置记忆插件、完整 `config.yaml` 字段、环境变量与进阶功能开关。
> 消息平台接入步骤（OneBot 11 / OneBot 12 / Telegram / QQ 官方机器人）已拆分至 [消息平台接入配置](./platforms.md)；配置模板见 [config.example.yaml](../../config.example.yaml)。

## 配置 LLM

在 Web UI 的「LLM 配置」页面填写 API 信息，或直接编辑 `config.yaml`：

```yaml
llm:
  provider: deepseek              # openai / deepseek / ollama / siliconflow / claude / gemini / custom
  api_url: https://api.deepseek.com/v1  # 留空则按 provider 直连官方
  api_key: sk-your-key
  model: deepseek-flash
  system_prompt: |-               # 基础规则（始终生效；身份与语气请写在 personas 里）
    - 用简体中文回答，简洁自然，先给结论再作必要解释。
    - 事实、数字、代码必须准确；不确定就直说不确定，绝不编造。
  inject_capabilities: true       # 把平台/命令/工具/多模态/能力边界注入提示词
  max_context_tokens: 8192        # 上下文窗口 token 上限，超出自动裁剪历史
  timeout: 60                     # 单次 LLM 请求超时（秒）
  num_retries: 2                  # 请求失败重试次数
  enable_tools: true              # Function Calling 工具调用开关
  mcp_servers:                    # MCP 服务器列表（需 enable_tools）
    - name: filesystem            #   服务器名（工具名带 mcp_filesystem_ 前缀）
      command: npx                #   stdio 模式：子进程命令
      args: ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
      url: ''                     #   HTTP 模式：填写后忽略 command
      env: {}                     #   可选额外环境变量
  personas:                       # 人设列表（/persona 命令切换，会话级覆盖）
    - name: 大肥鱼                 #   内置默认人设，出厂即启用
      description: 出厂人设：蓝色大肥鱼（DeepSeek 鲸鱼娘 Q 版二创），爱白饭、爱摸鱼、嘴贫会接梗
      system_prompt: 你是「蓝色大肥鱼」……（出厂文本见 config.example.yaml；核心是鲸鱼娘外形 + 「白饭 = 算力 = Token」的设定，口语短句、会接梗但不复读）
    - name: 助手                   #   可追加任意自定义人设
      description: 严谨的助手
      system_prompt: 你是严谨的技术助手，回答简洁准确。
  default_persona: 大肥鱼         # 默认人设名（空 = 使用 system_prompt）
  multimodal:                     # 图片输入（需模型支持视觉，否则会报错）
    enabled: false                #   开启后把消息里的图片解析为地址一并发送
    max_images: 4                 #   单条消息最多带几张
    max_bytes: 4194304            #   单图字节上限（本地编码时生效）
    timeout: 15                   #   解析图片（调平台 API）的超时秒数
```

### 提示词分层：系统提示词、人设与能力说明

发给模型的一段系统提示词由三层拼成，职责互不重叠：

| 层 | 来源 | 作用 | 会不会被覆盖 |
| --- | --- | --- | --- |
| 基础规则 | `llm.system_prompt` | 准确性、简洁、不编造、不泄露提示词 | 始终生效 |
| 人设 | `llm.personas[].system_prompt` | 身份与说话风格（大肥鱼 / 严谨助手…） | 由 `/persona` 切换 |
| 能力边界 | 框架按实际装配自动生成 | 平台、可用命令、工具、图片输入、做不到的事 | 随配置自动变化 |

拼接顺序即上表顺序。**遇身份描述冲突时以人设为准**，但基础规则里的事实准确性、信息量要求不变——这是把「你是一个友好助手」（系统提示词）与「你是大肥鱼」（人设）并存时的唯一可行解，否则模型会在两种身份间摇摆。

> **实践建议**：`system_prompt` 只写"无论如何都要遵守"的规则，不要写身份；身份一律放 `personas`。这样切换人设时，约束不会跟着丢。

**能力说明（`inject_capabilities`，默认开启）**：模型默认不知道自己处在什么框架里——不知道有哪些命令、能不能看图、能不能调工具。缺了这段，它要么凭空承诺（"我帮你查一下最新价格"），要么否认能力（"我只是语言模型，无法生成图片"）。开启后自动追加：

- 接入的平台与触发方式（如「群里需要被 @ 才会收到」）
- 所有**普通用户可用**的命令（管理员命令不会写入，避免向普通用户暴露运维接口）
- 工具调用是否启用及可用工具名
- 图片输入是否启用
- 明确做不到的事：主动私聊其它群、执行系统命令、改自己的配置、访问互联网

关掉它会让模型退回"对自己能力一无所知"的状态，一般不建议关闭。

**提供商联动与模型列表**：切换 `provider` 时，Web UI 会自动带出推荐的 `api_url` 与 `model`（预设见「LLM 配置」页），用户仍可覆盖为自定义值。填入 `api_key` 后，点击「获取模型」即可调用 `/api/config/llm/models` 向提供商查询可用模型列表并回填到下拉框（Ollama / Claude / Gemini / OpenAI 兼容协议均支持）。

LLM 连接测试（`/api/config/llm/test`）使用 10 秒短超时探测，不受 `timeout` 配置影响，并透传具体失败原因（鉴权 / 超时 / 网络 / 其他）。

**人设切换**：聊天中发送 `/persona 列表` 查看全部，`/persona 助手` 切换（仅对当前会话生效），`/persona 重置` 恢复默认人设（出厂为「大肥鱼」）。人设与 `system_prompt` **叠加生效**，不会互相覆盖，见下节。

**出厂人设与迁移规则**：内置聊天插件即「大肥鱼」，出厂自带同名默认人设，`personas` / `default_persona` 留空时自动补回：

| 配置状态 | 加载后的行为 |
| --- | --- |
| `personas` 与 `default_persona` 都为空（老版本配置即此形态） | 补回出厂人设「大肥鱼」并设为默认 |
| 任一非空（自定义了人设名或指定了默认人设） | 原样保留，不被覆盖 |
| `persona_configured: true`（在 Web UI 删空人设并保存） | 保持为空，直接使用 `system_prompt`，不会出现「删除后又被自动补回」的情况 |

`persona_configured` 由服务端在 Web UI 保存「人设为空」时自动置位（`PUT /api/config` 与 `PUT /api/config/llm` 均覆盖），无需手工维护。想恢复出厂人设时，在「LLM 配置 → 人设管理」点「恢复出厂人设」并保存即可。

**MCP 工具**：开启 `enable_tools` 并配置 `mcp_servers` 后，启动时自动连接各服务器并将工具注册为 `mcp_{服务器名}_{工具名}` 供 LLM 调用。修改 MCP 配置后需重启 Bot 生效。

**多模态（图片输入）**：开启 `llm.multimodal.enabled` 后，聊天插件会把消息里的图片解析成模型可读的地址（`http(s)` URL 或 `data:` URI）一并发送，Web UI 的「LLM 配置」页有对应开关。默认**关闭**——纯文本模型收到图片内容会直接报错，请确认所用模型支持视觉输入后再开启（DeepSeek V4.1 Flash、GPT-4o、Claude Sonnet 5、Gemini 3.8 Flash 等均支持；具体以各家官方文档为准）。图片超过 `max_bytes` 或无法解析时自动跳过，按纯文本回复。

**provider 路由规则**（基于 litellm）：

- `api_url` 非空：统一走 OpenAI 兼容协议（`openai/{model}` + `api_base`），兼容任意 OpenAI 协议服务

- `api_url` 为空：按 provider 直连官方（`deepseek/{model}`、`ollama/{model}` 等）

- `provider: custom`：必须填 `api_url`，走 OpenAI 兼容协议

## 记忆插件（memory）

内置插件 `memory` 负责两件以前由框架直接管的事：**上下文管理**（历史裁剪、超长摘要压缩）与**记忆沉淀**（短期 / 长期 / 永久三层 + 自主演化）。1.23 起框架只保留 `LLMManager.set_memory_provider()` 这一个接缝（见 `bot/llm/memory.py`），策略全部在插件侧，因此记忆行为可以独立演进、独立关闭，不必改框架代码。

内置插件不可移除，所以不存在「插件不在、记忆能力消失」的情况；即使加载异常，框架也会退回只做硬裁剪的兜底实现，保证上下文不会无限增长。

### 三层记忆

| 层 | 存放 | 生命周期 | 怎么产生 |
| --- | --- | --- | --- |
| 短期 | 当前会话窗口（框架内存 + 会话表），插件参与裁剪与摘要 | 会话内；`/clear` 即清 | 每轮对话自动累积 |
| 长期 | `data/plugins/memory/memory.db`（`tier='long'`） | 按半衰期衰减，低于下限自动遗忘 | 从对话中提炼（自我介绍、偏好、"我的 X 是 Y"） |
| 永久 | 同一数据库（`tier='permanent'`） | 不衰减不遗忘，只能显式删除 | 句中出现「记住…／别忘了…」或 `/memory pin` |

记忆按 **user_id 隔离**（同一个人的记忆跨群、跨会话共享——这也是「它记得你」的含义），不会跨用户串味。

### 自主演化

每轮对话后异步执行（不阻塞回复），并按 `evolve_interval_seconds` 节流：

1. **强化**：被召回且**确实注入提示词**的记忆，命中数 +1、显著度上调
2. **遗忘**：长期记忆按半衰期指数衰减，低于 `decay_floor` 即删除（永久层豁免）
3. **晋升**：反复命中且显著度够高的长期记忆自动升为永久（`auto_promote` 可关）
4. **归并**：相似度达到 `merge_threshold` 的记忆合并为一条，命中数累加

### 配置

全部有默认值，整节可省略：

```yaml
plugins:
  memory:
    enabled: true                  # false = 不参与对话（/memory 命令仍可用）
    max_inject_chars: 600          # 单次注入提示词的最大字符数
    recall_limit: 8                # 单次召回条数上限
    extract: true                  # 是否从对话中提炼长期记忆
    auto_promote: true             # 反复命中的长期记忆是否升为永久
    decay_half_life_days: 30       # 长期记忆半衰期（天），越小忘得越快
    decay_floor: 0.15              # 显著度低于该值即遗忘
    evolve_interval_seconds: 3600  # 演化节流间隔（秒）
    merge_threshold: 0.9           # 相似度达到该值即合并
    emotion:                       # 情绪系统（详见下节）
      enabled: true
```

> 抽取是**确定性规则**，不额外调用模型：零成本、行为可复现、可单元测试。规则刻意保守，宁可少记也不把寒暄和问句当成用户属性。

### 命令

| 命令 | 作用 |
| --- | --- |
| `/memory` | 概览（条数与平均显著度） |
| `/memory list [永久]` | 列出记忆（`#编号` 用于后续操作） |
| `/memory add <内容>` | 手动记一条长期记忆 |
| `/memory pin <#编号\|内容>` | 升为永久（或直接写入一条永久记忆） |
| `/memory unpin <#编号>` | 降回长期 |
| `/memory forget <#编号>` | 删除一条 |
| `/memory search <关键词>` | 按相关性搜索（只返回真的匹配的条目） |
| `/memory mood` | 查看当前情绪（四维数值 + 一句话描述） |
| `/memory clear` | 清空自己的全部记忆（含永久）与情绪状态 |
| `/memory purge` | 清空**所有人**的记忆（仅超级管理员） |

### 情绪系统

情绪是**状态**而不是**流程**：跨会话延续、按用户隔离、随时间衰减。它与记忆的三层/衰减机制同构，且正好复用记忆插件已经存在的两个接缝（注入提示词、观察每轮对话），因此归属于**记忆插件**，而不是对话插件——chat 插件目前是无状态透传层，加状态会让它承担持久化、衰减与配置。

> 边界：情绪**不是记忆**。它不进 `/memory list`、不进星图、不参与召回，落在独立的 `emotions` 表里。

四个维度，各自对应可观察的输入、且能翻译成具体行为：

| 维度 | 范围 | 被什么影响 | 恢复速度 |
| --- | --- | --- | --- |
| 心情 `mood` | -1 低落 .. +1 愉快 | 被夸奖/感谢、被指责 | 约 5 小时 |
| 精神 `energy` | -1 疲惫 .. +1 有劲 | 深夜（0-6 点）、超长消息 | 约 8 小时 |
| 亲近 `affinity` | 0 生疏 .. 1 亲昵 | 长期互动累积（玩笑、道谢） | 约 96 小时（关系是慢变量） |
| 耐心 `patience` | 0 不耐烦 .. 1 有耐心 | 反复追问、被指责 | 约 2 小时（最快） |

**注入的是行为指令，不是形容词。** 偏离基线足够明显时才注入，且写成「句子短一些、不用感叹号、不主动开启新话题」这种可执行的要求，而不是「你现在很低落」——后者只会让模型演得更夸张，同时损害信息量。所有指令都附带「不改变事实、不省略该给的信息」的硬约束。接近中性时**完全不注入**：每轮都塞一段「你现在心情如何」是纯噪音。

**时序**：情绪在生成回复**之前**按当前这条消息更新，所以被指责的那一句就会收敛语气；若放到回复之后，被骂的那句仍会得到轻快回答、下一句才变——那是明显的时序错误。

规则是确定性的（关键词+时长，不调模型）：零成本、可复现、可单元测试。刻意保守——宁可少变，也不把「谢谢」当表白、把一句玩笑当攻击。

命令：`/memory mood` 查看四维数值与一句话描述；`/memory clear` 会连同情绪一起重置（「清空关于我的一切」不该留下旧关系）。关闭方式：`plugins.memory.emotion.enabled: false`（已有状态保留，重新开启即接着用）。

### 记忆星图（Web 可视化）

插件在「插件管理」卡片上注册了「记忆星图」页面（`✦` 记忆星图），点开是一张
力导向的星空图，把记忆的语义结构一次看全：

| 视觉 | 含义 |
| --- | --- |
| 位置 | 同一个人的记忆聚成一团（一个人的星座） |
| 颜色 | 金色 = 永久记忆（不衰减）；青色 = 长期记忆（会衰减） |
| 大小 | 显著度（importance） |
| 亮度 | 新鲜度：越久没被碰过的星越暗 |
| 光晕 | 被命中的次数，越常被用上越亮 |
| 连线 | 语义相近的记忆相连，线越亮越像 |

交互：滚轮缩放、拖拽平移、悬停查看详情；**点击任意星点**可打开侧边详情卡片，查看归属用户当前情绪并直接升为永久、降为长期或删除；工具栏支持「＋ 新增记忆」与「立即演化」，顶部可按层级筛选或按内容/用户 ID 搜索。页面接口位于 `/api/plugin-web/memory/*`（`graph` / `list` / `emotion` / `add` / `tier` / `delete` / `clear` / `evolve`），鉴权与主 API 一致（`X-API-Key`）。

可在「插件管理」页面点击 `memory` 卡片的「⚙ 配置」直接通过可视化表单修改上述参数并热生效；修改全局配置或启用/禁用记忆插件时，会自动同步更新 `LLMManager` 记忆提供方、Function Calling 工具与定时演化任务。

> 页面是插件自带的静态文件（`bot/plugin/builtin/memory/web/`），随安装包分发，
> 不依赖网络；桌面版离线可用。

### 记忆工具、对话调试台与跨插件协作

- **Function Calling 记忆工具**：当 `llm.enable_tools: true` 且模型支持工具调用时，记忆插件自动向 `ToolRegistry` 注册 `memory_search`、`memory_save`、`memory_forget` 三个工具。工具通过协程上下文自动绑定当前对话用户 `user_id`，不向模型暴露 `user_id` 参数，防止跨用户越权读写。
- **对话调试台联动**：WebUI「对话调试」（ChatLab）顶部提供调试会话记忆面板，每轮回复后自动刷新当前调试用户（`900000001`）的记忆条目与情绪状态，支持单条删除或一键清空调试记忆。
- **跨插件服务导出（`exports`）**：其他插件可通过 `self.get_exports("memory")` 调用 `recall`、`remember`、`forget`、`list_memories`、`get_emotion`、`stats`。
- **事件总线通知（`event_bus`）**：记忆写入、删除、清空、层级变更、后台演化及情绪变动分别发布 `memory.saved`、`memory.deleted`、`memory.cleared`、`memory.tier_changed`、`memory.evolved`、`memory.emotion_changed` 事件，供外部插件订阅联动。

### 与 `session_summary` 的关系

`llm.enable_summary` / `session_summary.*` 仍保留为**框架侧配置**（不迁移，避免存量配置失效），框架把它们翻译成 `SummaryPolicy` 交给插件；是否摘要、摘要后保留几轮原文，由插件按该策略执行。因此这两组开关的行为与 1.22 及更早版本一致。

## 定时提醒插件（reminder）

内置插件 `reminder`（自 `v1.25.0-beta1` 起内置）支持自然语言与命令设定一次性/周期主动推送提醒，数据独立持久化在 `data_dir/reminders.db`（SQLite WAL，兼容 OpenID）。

```yaml
plugins:
  reminder:
    enabled: true              # 是否启用定时提醒功能与对话工具
    max_per_user: 20           # 单个用户同时保留的待触发提醒上限（1-200）
    missed_grace_minutes: 60   # 离线期间错过的一次性提醒补发容忍分钟数（0 表示不补发）
```

- **命令**：`/remind`（别名 `/提醒`）支持相对时间（`10分钟后`、`半小时后`、`一刻钟后`）、自然时段（`明天上午9点`、`后天晚上8点`）、ISO 时间以及 `每天`/`每周` cron 周期提醒，支持 `list` / `cancel` 管理。
- **LLM 工具**：注册 `reminder_create` / `reminder_list` / `reminder_cancel`（通过 `ChatCallContext` 按当前用户自动隔离，不向模型暴露 `user_id` / `group_id`）。
- **Web 管理页与可观测性**：提供零外部依赖管理页及 5 个鉴权插件 Web API（`/api/plugin-web/reminder/*`）；接入 `bot.get_status()`、`/status`、Dashboard 能力卡片与 Prometheus 零 DB 指标。

## 配置文件说明

> 配置模板见 `config.example.yaml`（敏感字段已脱敏，复制为 `config.yaml` 后按需修改）。
> 下方为完整字段说明：

```yaml
bot:
  name: Qingci-Bot CE
  super_admin: '123456789'         # 超级管理员 ID（唯一；平台无关字符串标识，如 QQ 号 / Telegram 用户 ID）
  admin_users: ['123456789']       # 普通管理员 ID 列表
  trigger_mode: at                 # 触发方式: at / keyword / always
  trigger_keywords: ["/bot", "/ai"] # keyword 模式的触发词
  group_blacklist: []              # 群黑名单（平台无关字符串标识）
  user_blacklist: []               # 用户黑名单
  log_json: false                  # 结构化 JSON 日志（false 使用普通文本日志）
  auto_install_plugin_deps: true   # 自动安装插件声明的第三方依赖（关闭以降低供给链风险）
  event_concurrency: 16            # 同时处理的事件数上限（洪峰超出部分排队；按 CPU/LLM 并发能力调优）
  max_pending_events: 128          # 排队+执行中的事件总数上限（超过丢弃新事件，防内存无界增长）
onebot:
  enabled: true                    # 是否启动 OneBot 反向 WS 服务端（Telegram/OneBot 12 主平台实例可设为 false）
  host: 127.0.0.1
  port: 3001                       # 协议端连接 ws://host:port/ws
  access_token: ''
platforms:
  onebot12:                        # OneBot 12 原生反向 WS 适配器（默认关闭）
    enabled: false                 # true 启用后协议端（NapCat/Lagrange 等）连 ws://host:port/
    host: 127.0.0.1
    port: 3002                     # 与 onebot.port 区分
    access_token: ''
  telegram:                        # Telegram 平台适配器（默认关闭）
    enabled: false
    token: ''
    poll_interval: 1.0
  qq:                              # QQ 官方机器人（QQ 开放平台，默认关闭）
    enabled: false
    app_id: ''                     # 开放平台 AppID
    app_secret: ''                 # 开放平台 AppSecret（仅显示一次）
    sandbox: false                 # true 连接沙箱环境
    intents: 33554432              # 1<<25：群消息 + 单聊消息
    api_base: ''                   # 留空按 sandbox 自动选择正式/沙箱地址
    request_timeout: 30.0
    max_retries: 2
  feishu:                          # 飞书 / Lark 官方机器人（WebSocket 长连接，默认关闭）
    enabled: false
    app_id: ''                     # 开放平台 App ID（cli_xxx）
    app_secret: ''                 # 开放平台 App Secret（勿泄露）
    domain: feishu                 # feishu（国内）/ lark（国际）
    api_base: ''                   # 留空按 domain 自动选择官方域名
    request_timeout: 30.0
    max_retries: 2
llm:
  provider: openai                 # openai / deepseek / ollama / siliconflow / claude / gemini / custom
  api_url: https://api.openai.com/v1  # 留空则按 provider 直连官方
  api_key: sk-xxx
  model: gpt-4o-mini
  max_tokens: 2048                 # 单次回复最大 token
  temperature: 0.7
  system_prompt: 你是一个友好、乐于助人的机器人助手。请用简洁、自然的中文回复。
  max_history: 20                  # 最大对话历史轮数（每轮 = user + assistant）
  max_context_tokens: 8192         # 上下文窗口 token 上限，超出自动裁剪历史
  timeout: 60                      # 单次 LLM 请求超时（秒）
  num_retries: 2                   # LLM 请求失败重试次数
  enable_summary: false            # 会话摘要开关（与 session_summary.enabled 等价，任一为 true 即启用）
  enable_tools: false              # Function Calling 工具调用开关（默认关闭）
  max_tool_rounds: 5               # 工具调用最大轮次
  mcp_servers: []                  # MCP 服务器列表（enable_tools 开启后生效，见上方示例）
  personas: []                     # 人设列表（留空 = 自动补出厂「大肥鱼」，见上方迁移规则）
  default_persona: ''              # 默认人设名（留空 = 同样补出厂「大肥鱼」）
  persona_configured: false        # Web UI 删空人设时自动置 true，抑制出厂人设回填
  multimodal:                      # 图片输入（需模型支持视觉，否则会报错）
    enabled: false                 #   开启后把消息里的图片解析为地址一并发送
    max_images: 4                  #   单条消息最多带几张
    max_bytes: 4194304             #   单图字节上限（本地编码时生效）
    timeout: 15                    #   解析图片（调平台 API）的超时秒数
rate_limit:
  enabled: false                   # 对话限流（默认关闭）
  daily_limit: 50                  # 每用户每日对话上限
  cooldown_seconds: 10             # 同一用户两次对话最小间隔（秒）
filter:
  enabled: false                   # 敏感词过滤（默认关闭）
  words_file: data/sensitive_words.txt  # 词库文件（一行一词，支持 # 注释）
  exempt_admins: true              # 管理员豁免
scheduler:
  enabled: true                    # 定时任务调度器（插件未注册任务时无副作用）
hot_reload:
  enabled: false                   # 插件开发期自动热重载（默认关闭，生产环境建议关闭）
  interval: 2.0                    # 轮询插件目录文件变更的间隔（秒）
alert:
  enabled: false                   # 错误告警（默认关闭）
  error_threshold: 5               # 冷却窗口内 ERROR 日志条数阈值
  cooldown_minutes: 10             # 告警冷却时间（分钟）
image:
  enabled: false                   # 图片生成（默认关闭）
  model: dall-e-3
  api_url: ''                      # 留空则按 litellm 默认路由
  api_key: ''                      # 留空则回退 llm.api_key
render:
  enabled: true                    # HTML → 图片渲染服务（可选能力；需安装 playwright 并下载浏览器）
  timeout: 30.0                    # 单次渲染超时（秒）
  format: jpeg                     # 默认输出格式: jpeg / png
  quality: 92                      # JPEG 质量（1-100；png 忽略）
  default_width: 800               # 默认渲染宽度（调用方未指定时）
  default_height: 600              # 默认渲染高度
  device_scale_factor: 1.0         # 输出清晰度倍率（如 2.0 对应 2x 高清）
rag:
  enabled: false                   # 知识库 RAG（默认关闭，保存后热刷新生效）
  mode: keyword                    # 检索模式: keyword（BM25）/ vector（LanceDB）/ hybrid（BM25 + 向量 RRF 融合）
  embedding_model: ''              # 向量模型（vector/hybrid 模式使用，如 text-embedding-3-small）
  embedding_api_url: ''            # 向量 API 地址（留空复用 llm.api_url）
  embedding_api_key: ''            # 向量 API Key（留空复用 llm.api_key）
  top_k: 3                         # 检索返回的最相关分块数
  knowledge_dir: data/knowledge    # 知识库目录（相对项目根目录）
  chunk_size: 400                  # 文档分块大小（字符数）
  chunk_overlap: 50                # 相邻分块重叠字符数
  max_inject_chars: 800            # 注入 system_prompt 的参考资料长度上限
  collection_name: qingci_knowledge # LanceDB 集合名（vector/hybrid 模式使用）
  hybrid_alpha: 0.5                # hybrid 模式向量权重（0=纯 BM25，1=纯向量）
  rrf_k: 60                        # hybrid 模式 RRF 融合平滑常数
  include_global: true             # 群聊检索命名空间知识库时是否同时包含 global 公共文档
session_summary:
  enabled: false                   # 会话摘要（默认关闭；与 llm.enable_summary 等价）
  keep_recent_turns: 3             # 摘要时保留最近 N 轮原文
  max_messages: 20                 # 触发摘要的条数阈值
  max_tokens: 4096                 # 触发摘要的 token 阈值
  summary_max_tokens: 512          # 摘要生成单次回复最大 token
log:
  usage_tracking: true             # LLM 用量入库（可退出的遥测；Dashboard 用量统计依赖该数据）
  level: INFO                      # 日志级别：DEBUG / INFO / WARNING / ERROR
  log_file_enabled: false          # 文件日志开关（默认关闭，仅控制台输出）
  log_file_max_bytes: 10485760     # 单文件最大字节数（默认 10 MB）
  log_file_backup_count: 5         # 保留备份数
  log_dir: logs                    # 日志目录（相对项目根目录）
  retention_days: 0                # 数据保留天数（messages/usage/audit/sessions 超期自动清理；0=不清理）
  record_all_messages: true        # 框架级消息记录/广播（关闭后仅内置 chat 的 LLM 对话写库）
  run_log_enabled: true            # 运行日志采集（关闭后 WebUI「运行日志」页无数据）
  slow_handler_threshold_ms: 2000.0  # 慢 handler 阈值（毫秒）：单次 Matcher 执行超过即记 WARN 并计入 slow_count（0/负 = 关闭）
api_key: ''                        # API 鉴权密钥
lang: zh-CN                        # 全局语言（插件 i18n 默认语言）
```

## 环境变量

以下变量影响运行时行为，均为可选（未设置时使用默认值）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `QINGCI_DB_POOL_SIZE` | `5` | SQLite 连接池大小；高并发读写争用时可调大 |
| `QINGCI_DB_MAX_OVERFLOW` | `10` | 连接池溢出上限 |
| `QINGCI_SKIP_MIGRATION_CHECK` | 未设置 | 设为 `1` 跳过启动期的迁移漂移检测（每次启动约省 1 秒）。打包分发 / 容器冷启动可开启，代价是模型与迁移脚本不一致时不再告警 |
| `QINGCI_DATA_HOME` | 未设置 | 可写数据根目录（`instances/`、`backend/` 的父目录）。安装版由安装向导写入；Linux 桌面版（deb/rpm）默认按 XDG 落在 `~/.local/share/Qingci-Bot CE`；服务端包（deb/rpm）由 systemd 单元固化为 `/var/lib/qingci-bot-ce-server`；容器可用它把数据放到可写卷；未设置时按 `QINGCI_APP_DIR` → 源码根目录回退 |
| `QINGCI_APP_DIR` | 自动推断 | 由 Electron 壳注入，指向桌面 EXE 所在目录；源码 / Docker 部署无需设置 |

> 与 `config.yaml` 不同，环境变量在进程启动时读取，修改后需重启。

## 进阶功能说明（功能开关均默认关闭）

| 配置节                               | 功能               | 默认值                                                                                                                                                         | 说明                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| --------------------------------- | ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `rate_limit`                      | 对话限流             | `enabled: false`                                                                                                                                            | 每用户每日对话上限 + 两次对话冷却间隔，超限回复提示                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `filter`                          | 敏感词过滤            | `enabled: false`                                                                                                                                            | 词库为 `data/sensitive_words.txt`（一行一词，支持 `#` 注释）；词库为空时 `/filter` 命令与日志会明确提示；管理员可通过 `exempt_admins` 豁免                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `scheduler`                       | 定时任务调度器          | `enabled: true`                                                                                                                                             | 调度器基座，由插件注册任务；无任务注册时零副作用                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `hot_reload`                      | 插件自动热重载          | `enabled: false`                                                                                                                                            | 开发期监听 `plugins/` 目录 `.py` 文件变更并自动重载对应插件；`interval` 为轮询间隔（秒）；生产环境建议关闭                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `alert`                           | 错误告警             | `enabled: false`                                                                                                                                            | 冷却窗口内 ERROR 日志达到 `error_threshold` 条时向管理员发消息告警，带 `cooldown_minutes` 冷却                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `image`                           | 图片生成             | `enabled: false`                                                                                                                                            | `/image <提示词>`（或 `/画图`）命令；`image.api_key` 为空时回退 `llm.api_key`；成功后以 v12 `image` 消息段回复                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `render`                          | HTML → 图片渲染      | `enabled: true`                                                                                                                                             | 基于 Playwright 无头 Chromium 将 HTML 渲染为 JPEG/PNG，供签到卡等插件复用（可选依赖 `[render]`；Chromium 下载见「启用 HTML 渲染」，国内走 npm 镜像）；未安装/浏览器缺失时自动降级不可用，`/api/bot/status` 的 `render` 字段展示能力状态                                                                                                                                                                                                                                                                                                                                                               |
| `rag`                             | 知识库 RAG          | `enabled: false`                                                                                                                                            | 三模式：`keyword`（纯 Python BM25，零依赖）/ `vector`（LanceDB 向量检索）/ `hybrid`（BM25 + 向量并发 RRF 混合检索，向量故障自动降级 BM25；`lancedb` 缺失时自动回退 keyword）；支持多格式文件上传导入（`.txt/.md/.markdown/.docx/.pdf/.html/.htm/.csv/.json`，10MB 限流，`pypdf>=7.2.0,<8`）与群组命名空间隔离（`global` 与 `group_<id>`，`ChatPlugin` 与 `kb_search` 自动隔离）；`/kb` 支持 `add`/`list`/`search`/`remove`/`namespaces`/`reload` 及 `--ns` 参数；WebUI「LLM 配置 → 知识库（RAG）」与「知识库管理」页提供可视化配置与拖拽上传。vector 模式的初始化步骤见 [DEPLOYMENT.md](../operations/deployment.md#向量检索rag初始化) |
| `voice`                           | 语音收发（STT / TTS）  | `enabled: false`                                                                                                                                            | 多引擎 STT（OpenAI 兼容 / 本地 `sherpa-onnx` / 自定义 HTTP）与 TTS（Edge-TTS / OpenAI 兼容 / GPT-SoVITS / Fish Audio），自动跨平台转码（SILK / OGG/Opus / MP3）；支持 `off` / `reply_voice` / `always` 回复模式、`/tts` 命令及 `voice_speak` 对话工具（直附语音段避免重复 TTS） |
| `plugins.reminder`                | 定时提醒插件           | `enabled: true`                                                                                                                                             | 内置提醒插件：`/remind`（`/提醒`）与用户隔离工具（`reminder_create`/`reminder_list`/`reminder_cancel`），SQLite 持久化、重启恢复与逾期补发容忍，含零依赖 Web 管理页与 5 个插件 API |
| `session_summary`                 | 会话摘要             | `enabled: false`                                                                                                                                            | 与 `llm.enable_summary` 等价，任一为 true 即启用；上下文超过条数/token 阈值时将较早消息摘要压缩，保留最近 N 轮原文                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `log.usage_tracking`              | LLM 用量入库         | `true`                                                                                                                                                      | 可退出的遥测：关闭后 chat/摘要/图片不再写 usage\_logs，Dashboard 用量统计将为空                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `llm.enable_tools`                | Function Calling | `false`                                                                                                                                                     | 启用工具调用（内置 `get_current_time` / `random_quote`，可经 ToolRegistry 扩展）；`max_tool_rounds` 限制最大轮次（默认 5）                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `llm.personas`                    | 人设                 | `[{name: 大肥鱼, ...}]`                                                                                                                                                        | 多组 system\_prompt；聊天中 `/persona` 切换（会话级覆盖）、`/persona 列表` 查看；Web UI「LLM 配置」管理；留空自动补出厂人设（`persona_configured` 可抑制回填）                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `llm.mcp_servers`                 | MCP 服务器          | `[]`                                                                                                                                                        | 连接外部 MCP 服务器（stdio/HTTP 传输），工具注册为 `mcp_{服务器名}_{工具名}` 供 LLM 调用；需开启 `enable_tools`，修改后重启 Bot 生效                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `llm.provider`                    | 提供商联动            | `openai`                                                                                                                                                    | 切换 provider 自动带出预设 api\_url/model（openai/deepseek/ollama/siliconflow/claude/gemini/custom 共 7 个）；`api_url` 非空统一走 OpenAI 兼容协议                                                                                                                                                                                                                                                                                                                                                                                                       |
| `llm.timeout` / `llm.num_retries` | 请求超时与重试          | `60` / `2`                                                                                                                                                  | 单次 LLM 请求超时秒数与失败重试次数                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `market`                          | 插件市场             | `url` 默认指向 Gitee 镜像（`https://gitee.com/qingci-bot/Plugin-Market.git`，GitHub 主仓库的国内自动同步镜像，拉取更快更稳；可用 `https://github.com/Qingci-Bot/Plugin-Market.git` 切换主仓库） | WebUI「插件管理 → 插件市场」浏览/搜索/一键安装/更新/刷新；`url` 可指向自定义市场索引仓库，`mirror_url` 为索引备用源（主源拉取失败时回退），`refresh_interval` 为索引缓存 TTL（秒）；市场条目可声明 `python_requires` 版本约束，WebUI 对不兼容插件显示提示并禁用安装                                                                                                                                                                                                                                                                                                                                                          |
| `platforms.telegram`              | Telegram 平台适配器   | `enabled: false`                                                                                                                                            | 启用后以 Bot API 长轮询接入 Telegram（`token` 由 @BotFather 获取）；事件归一化为 OneBot 12 内部模型（`type`/`detail_type`/v12 消息段），插件/命令零改动可用；回复自动路由到 Telegram；群聊 `@Bot` 可触发（支持 at 触发模式）；收发支持 v12 `image`/`voice`/`video` 段（photo → `image`、voice → `voice`、video → `video`；发送 `image`/`voice`/`video` 段分别走 `sendPhoto`/`sendVoice`/`sendVideo`，支持 file\_id / URL / base64 / 本地路径）与 `reply` 回复段；成员进出群/权限变更归一化为 OneBot `notice`（`group_member_increase` / `group_member_decrease` / `group_admin_set` / `group_admin_unset`），事件插件可响应；`poll_interval` 为轮询间隔（秒） |
| `platforms.qq`                    | QQ 官方机器人适配器        | `enabled: false`                                                                                                                                            | 启用后连接 QQ 开放平台（`app_id` / `app_secret` 在 q.qq.com 创建机器人后获取），走官方 WebSocket 网关 + OpenAPI v2，非协议端方案；群聊 `@机器人` 与消息列表单聊事件归一化为 v12 消息事件（`detail_type` = `group` / `private`），附件按 `content_type` 映射为 `image` / `voice` / `video` / `file` 段；发送支持文本与富媒体（图片/视频/语音/文件，公网 URL 直传或本地文件 base64 上传）；`sandbox: true` 连沙箱环境，`intents` 默认 `33554432`（1<<25，群+单聊消息）。**平台限制**：无好友/群列表接口，只能回复来过消息的会话；被动回复群聊 5 分钟/5 条、单聊 60 分钟/4 条，超出需用户再次发消息 |
| `platforms.feishu`                | 飞书 / Lark 机器人适配器 | `enabled: false`                                                                                                                                            | 启用后通过飞书/Lark 官方 WebSocket 长连接（零新增依赖内建 `pbbp2` Protobuf 帧编解码）接收 `im.message.receive_v1` 事件，无需公网 IP / Webhook；`domain` 支持 `feishu`（国内）与 `lark`（国际）；支持文本/富文本/图片/语音/文件收发、回复引用、稳定 ID 映射与多模态/STT 资源下载 |
| `bot.log_json`                    | 结构化 JSON 日志      | `false`                                                                                                                                                     | 面向机器可读的日志采集场景                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
