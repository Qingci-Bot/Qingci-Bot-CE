# Changelog

All notable changes to Qingci-Bot CE will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

## \[1.21.0] - 2026-11-17（Linux 分发改为 deb / rpm：新增 headless 服务端包，修复三处 Linux 阻断缺陷）

**破坏性变更**：Linux 不再提供 AppImage，改为原生包管理的 **deb**（Debian / Ubuntu）与 **rpm**（Fedora / RHEL / openSUSE）。运行时协议与配置完全不变，仅分发形态变更。

### Added

- **Linux 服务端包（headless + systemd）**：新增 `scripts/pack_linux_server.sh`，用 `dpkg-deb` / `rpmbuild` 原生打 `qingci-bot-ce-server` 包（不引入 fpm），产出 deb 与 rpm。不打包 Electron 壳，纯 Python 冻结产物 + systemd 单元，适配无桌面服务器。布局遵循 FHS：程序 `/opt/qingci-bot-ce-server`、实例数据 `/var/lib/qingci-bot-ce-server/instances/<name>`、日志 `/var/log/qingci-bot-ce-server/`；安装即创建系统用户 `qingci-bot` 并注册 / `enable` 单元 `qingci-bot-ce.service`（首次安装不自动 `start`，确认配置后手动启动）；卸载保留实例数据，`apt purge` 才清除。服务单元含基础加固（`ProtectSystem=full`、`ProtectHome=true`、`NoNewPrivileges`、显式 `ReadWritePaths`）
- **桌面版 deb / rpm**：`desktop/electron/package.json` 的 `build.linux.target` 由 AppImage 改为 deb + rpm，补齐 `deb.depends` / `rpm.depends`（GTK3 / NSS / libnotify / libXtst 等 Electron 运行时库）、`maintainer`、`synopsis` 与 `description`

### Changed

- **发布流水线**：`release.yml` 的 `linux-appimage` job 替换为 `linux-deb-rpm`，前置安装 `rpm` / `fakeroot` / `xz-utils` / `file`（electron-builder 的 rpm 目标经 fpm 调 rpmbuild）；一次产出 4 个 Linux 包（桌面版 + 服务端版，各 deb / rpm）。Release 说明同步更新
- **`ci-desktop.yml` 配置断言加固**：锁定 Linux 目标必须同时包含 deb 与 rpm、禁止回退到 AppImage，并校验两类 `depends` 非空
- **Linux 桌面版数据目录改按 XDG 规范**：由 `~/.config/Qingci-Bot CE` 改为 `$XDG_DATA_HOME/Qingci-Bot CE`（默认 `~/.local/share/Qingci-Bot CE`）。数百 MB 的后端与实例数据不应放在配置目录，也避免被「清理配置目录」误删；`QINGCI_DATA_HOME` 仍可覆盖
- **`build-linux.sh` / `build.bat` 补分发 `config.example.yaml`**：首次启动创建实例时以其为模板，此前未随产物复制，frozen 模式下新实例只能得到仅含平台字段的精简配置
- 文档同步：PACKAGING（新增 Linux 打包章节，含两款包对照表与「为何不用 AppImage」）、SETUP（发行版包安装与 systemd 运维）、CONFIGURATION / TROUBLESHOOTING（数据目录说明）、CONTRIBUTING / README

### Fixed

- **Linux 下后端无法启动（权限位丢失）**：adm-zip 在非 Windows 平台解压时不还原 zip 内的 Unix 权限位，一律按 `0o666` 落盘，PyInstaller 主程序丢失可执行位后 spawn 报 EACCES，表现为「后端进程启动失败」且日志无权限线索。新增 `ensureBackendExecutable()` 按 zip 清单逐项还原 mode，清单缺失权限信息时兜底为主程序补 `0755`
- **Linux 下内置 uv 永远定位不到**：`bot/plugin/deps.py` 的 `_bundled_uv()` 写死 `uv.exe`，而 Linux/macOS 的 uv 无扩展名，导致插件依赖安装退化为较慢的内嵌 pip。改为按 `uv.exe` → `uv` 依次探测
- **`desktop/py/relaunch.py` 在 POSIX 下未真正脱离父会话**：此前仅设置 Windows 专属的 `DETACHED_PROCESS` / `CREATE_NEW_PROCESS_GROUP`（POSIX 上取 0，等于无操作），主进程退出时同会话的助手可能收到 SIGHUP 被终止，切换实例 / 重启流程半途而废。新增 `_spawn_detached()`，POSIX 改用 `start_new_session=True`
- **Electron 开发模式在 Linux 找不到 venv 解释器**：`resolvePython()` 只查找 `Scripts/python.exe`，改为同时探测 `.venv/bin/python`
- **electron-builder 打 deb / rpm 时报 `Please specify project homepage`**：`desktop/electron/package.json` 原缺 `homepage` / `repository` 字段。AppImage 走的是另一条打包路径、不校验该项，切到 deb / rpm 后 `FpmTarget` 强制要求，首轮 CI 构建即在此失败。补齐 `homepage`、`repository`，并把 `author` 规范为 `名字 <URL>` 形式
- **发布流水线漏收桌面版安装包**：electron-builder 按 `build.directories.output` 输出到 `dist/electron`，而上传步骤只 glob `dist/linux`，桌面版 deb / rpm 永远不会被上传。新增归集步骤把 `dist/electron/*.deb|*.rpm` 复制到 `dist/linux`，复制不到时直接报错而不是静默跳过
- **Windows 打包在产物就绪后仍判失败**：`build-electron.bat` 调用 `electron-builder --win` 未关闭自动发布，tag 触发时它会尝试把 nsis 产物直接发布到 GitHub，缺 `GH_TOKEN` 便报错退出——而此时 `Setup-x64.exe` 与 blockmap 其实都已生成。`package.json` 增加 `"publish": null`、bat 补 `--publish never`，发布统一交给 `release.yml` 的 `gh release upload`

## \[1.20.0] - 2026-11-12（P1 架构分层与能力开放：错误模型、ABI 探测、配置 schema、大组件拆分与 CI 分级）

P1 路线图全部完成。插件 / 平台 / Web API 等对外行为向后兼容，内部架构分层与扩展能力显著增强。全量 757 项测试，覆盖率 64.32%。

### Added

- **统一错误模型**：新增 `bot/errors.py`，`AppError` 基类携带机器可读错误码（`code`）与可选 `detail`，并提供 `to_dict()` 结构化输出（供 API / 日志按错误码分类）。既有错误类经**多继承**并入且语义全兼容：`MarketError` / `HtmlRenderError`（原模块 re-export，错误类唯一定义在 errors.py）、`EventContractError(AppError, ValueError)`、`TelegramAPIError(AppError, RuntimeError)`（error_code / description 字段保持）；新增 `PluginLoadError` / `PluginDependencyError` / `PluginInstallError`（保持 ValueError 语义），替换 manager / installer 的 17 处裸 `raise ValueError`。新增 `tests/test_errors.py`（10 项）锁定 isinstance 链、str 输出、code 唯一性与 re-export 同类
- **插件 ABI 能力探测（解除 SDK 精确钉版）**：`qingci-plugin-sdk` 依赖从 `==1.15.2` 放宽为 `>=1.15.2,<2.0.0` 区间；新增 `bot/plugin/abi.py` 持有框架实际消费的全部 SDK 符号清单（`REQUIRED_SYMBOLS`，AST 扫描提取）与兼容区间（`SDK_ABI_RANGE`），启动时版本区间 + 符号清单双检（问题 ERROR 级留痕）。CI「Verify SDK version」步骤同步改为区间语义（安装 / 锁定版本落在 pyproject 区间内 + 锁文件双检）；SDK minor 升级此后只需跑通探测 + 全量测试即可合入
- **配置 schema 生成器（WebUI 表单单一来源）**：新增 `bot/config_schema.py` 与 `GET /api/config/schema` 端点——从 Pydantic 配置模型导出 JSON Schema（draft 2020-12），字段 / 类型 / 默认值 / 描述全部来自模型定义；敏感字段（token / secret / password / api_key 启发式）统一打 `x-secret` 标记 + `format: password`，前端据此渲染密码输入框与空值保护。`is_secret_field` 成为敏感判定唯一实现，主配置与插件配置脱敏规则合一（消除两处漂移）。新增 `tests/test_config_schema.py`（8 项）锁定 schema ↔ 模型 ↔ config.example.yaml 三方一致
- **Chromium/playwright 按需化**：`build.bat` / `build-linux.sh` 新增 `--no-browser` 跳过 Chromium 捆绑（产物轻约百 MB，渲染能力按需事后 `playwright install chromium`）；Release 工作流手动触发新增 `bundle_browser` 输入。**默认仍捆绑**，保持桌面 EXE 开箱可渲染的既有承诺；pip / Docker / install.sh 默认安装路径本就不含渲染依赖（仅 `[render]` extra 携带）

### Changed

- **AppScope 收口进程级全局（P1）**：新增 `bot/core/scope.py`，把 `bot/core/bot.py` 的 DI 容器、`bot/db/engine.py` 的引擎与会话工厂、`bot/llm/litellm_adapter.py` 的延迟导入模块、`bot/logformat.py` 的运行日志 Handler 统一收进 `AppScope`；这些模块不再各自声明 `global`，全部入口函数签名与行为不变，`reset_scope()` 提供测试隔离（只清引用、不释放资源）。锁、模块内缓存、路径状态与后台任务句柄按职责留在原模块
- 同步调整 3 个测试里对私有全局的清理方式（`_engine._engine = None` 等）为经作用域读写；新增 `tests/test_app_scope.py`（7 项）验证入口等价、引擎生命周期、litellm 缓存、日志 Handler 与作用域隔离。ARCHITECTURE / CODING_STANDARDS 补充全局状态边界约定

- **DI 双轨合一（P1）**：`bot/core/di.py` 把 `inject` / `inject_sync` 两份重复实现、三份重复的生命周期解析收敛为一组同步核心方法（`_instantiate` / `_resolve_core` / `_resolve_direct` / `_inject_core` / `_register_instance`）；async 公开 API 只负责加 `asyncio.Lock` 后调用同一核心，全部公开签名保持兼容。文件 536 → 452 行，净减 84 行
- 修正两处一致性缺陷：`resolve_sync()` 此前对 `register_as()` 的接口绑定返回 `None`，与自身文档「语义与 `await resolve()` 一致」不符（现有调用方 `get_bot()` 不涉及该路径）；`_unwrap_optional()` 增加对 PEP 604 `X | None` 的支持，修复项目启用 ruff UP045 后这类注解静默漏注入
- 新增 `tests/test_di_contract.py`（12 项）锁定 async / sync 等价、三种生命周期、接口绑定、注入与查询

- **PluginManager 门面拆分（P1）**：`bot/plugin/manager.py` 1343 → 832 行，按职责分组以 mixin 组合拆出：`manager_web.py`（Web 管理页面挂载 / 插件级 Web API / 配置 Schema 与配置值读写 + `_AuthStaticFiles`）、`manager_metrics.py`（Matcher 执行指标 + `MatcherMetrics`）、`_rwlock.py`（热重载读写屏障）、`_loading.py`（加载辅助纯函数）。公开 API 与插件加载语义（写锁交换 / 失败回滚 / 重名覆盖补偿）逐行保持；各分组状态仍由 `PluginManager.__init__` 统一持有，mixin 仅承载方法。`webapi.mount_plugin_apis` 改用 `_ManagerLike` Protocol 解除对具体类的类型耦合
- **前端大组件拆分（P1）**：`PluginManager.vue` 1465 → 568 行，拆出 `plugin/CommandTab.vue`（命令管理 Tab）、`plugin/MarketTab.vue`（插件市场 Tab，含市场源切换与请求竞态序号）、`plugin/PluginConfigDrawer.vue`（配置抽屉，状态内聚经 `ref.open(plugin)` 打开）；`Settings.vue` 822 → 558 行，拆出 `settings/DataManagementCard.vue`（备份 / 下载 / 恢复 / CSV 导出）与 `settings/AuditLogCard.vue`（审计日志）。Tab 组件随 v-if 挂载自动拉取，行为等价；scoped 样式随职责随迁
- **CI 路径分级（P1）**：三个 CI 工作流统一引入 `changes` job（dorny/paths-filter）+ 条件执行——Docker 构建 / Python 3.11 兼容矩阵 / 依赖审计 / install.sh 冒烟及前端、桌面壳检查按变更路径判定，未命中路径输出 Skipped（分支保护计为通过）；纯文档 PR 不再触发无关全量构建。`Lint/Type/Test` 恒跑（test_docs / 许可证头与全仓相关）
- CONTRIBUTING.md 同步 CI 路径分级说明与 SDK 区间约束描述

## \[1.19.4] - 2026-11-12（版权厘清、许可规范化与文档体系重组）

无新增功能，运行时行为保持不变；本次为版权 / 许可声明规范化与文档体系重组。

### 版权与许可

- **版权归属厘清**：CE 与 Plugins-SDK 原为 Zhou Zhe (aka luoqingci) 的个人项目、后转入 Qingci-Bot 组织维护，版权完整、排他地归个人所有，组织**不是共同版权人**。全部 219 个源码文件的版权行统一为单一版权人；Plugin-Market / hello 为组织下从零开发，版权归 Qingci-Bot Organization
- **LICENSE 恢复 GPLv3 官方全文**：从 FSF 官方 `gpl-3.0.txt` 重建（674 行），仅替换 3 行示例占位符（项目名 / 版权人 / 终端交互示例），其余一字未改
- **新建 `NOTICE`**：承载 §7 附加条款（保留声明 / 修改版须改名 / 不得暗示背书）与「永久、不可撤销、全球、非独占 GPLv3 许可 + 以组织名义维权」的中英双语书面授权（明确不转移版权、不影响 GPLv3 第 10 条下游自动许可、贡献者保留各自贡献版权）
- 所有源码文件带 `Copyright (C) 2026 Zhou Zhe (luoqingci)` 与 `SPDX-License-Identifier: GPL-3.0-or-later`；新增 `scripts/license_headers.py`（`--check` 检查 / `--fix` 幂等补齐与旧文本安全迁移）与 `tests/test_license_headers.py`，CI 防止后续源码漏写声明
- `pyproject.toml` 的 `license-files = ["LICENSE", "NOTICE"]`（`setuptools>=77`）确保两者随 wheel 分发

### 文档体系

- **README 瘦身**：635 → 133 行，只留门面（简介 / 特性 / 快速开始 / 文档导航 / 合规声明 / 开发计划 / 许可）；使用指南拆为 `docs/SETUP.md`（243 行）与 `docs/CONFIGURATION.md`（238 行）
- **错位修正**：`ARCHITECTURE.md` 的生产部署段迁至 `docs/DEPLOYMENT.md`；`PLUGIN_DEV.md` 1755 → 1493 行，前端 / API / 打包分别拆为 `docs/FRONTEND.md` / `docs/API.md` / `docs/PACKAGING.md`，API 端点与真实路由校准并补齐 backup 的 `/db/download` 与 `/restore`
- **欠缺补齐**：新增 `docs/TROUBLESHOOTING.md` 与 `CODE_OF_CONDUCT.md`；`docs/PROJECT_STRUCTURE.md` 新增文档职责矩阵；README 导航表、目录树与全部交叉引用锚点同步
- `tests/test_docs.py` 的 `DOCS` 清单扩至 15 份，代码块语法 / 导入符号 / 相对链接检查覆盖全部文档；删除与 CONTRIBUTING 重复的「运行测试 / 代码质量」段落

## \[1.19.3] - 2026-11-11（文档合规、去冗余与契约化重构）

无新增功能，运行时行为保持不变；本次为代码去重、类型契约化、测试加固与文档 / 许可更新。
本版归集自 1.19.2 以来的 5 批改动：文档与许可条款、去冗余瘦身、P0 行为锁定、P1 两个阶段。

### 配置契约与适配器边界（P1 第二阶段）

- **配置示例补齐**：`config.example.yaml` 顶层只有 18 节，而 `AppConfig` 有 20 个字段，缺 `plugins` / `lang`；已补齐并加注释
- 新增 `tests/test_config_example_contract.py`：锁住「示例顶层节 == 模型字段」「无未知键」「无缺失必填字段」「示例可解析为 `AppConfig`」。Pydantic 默认忽略未知键，写错字段名会被静默吞掉，故必须显式检查；示例带大量手写注释，刻意不做生成替换
- `validate_v12_event()` 新增 `required` 参数；`PlatformAdapter.emit_event()` 在边界对 v12 事件做**非阻断**结构检查（只要求 `type` / `detail_type`），缺字段只记 WARNING、原样转发，不改变事件传递
- 新增 9 项契约测试；全量 708 项测试，覆盖率 63.31%；ARCHITECTURE.md 补充配置契约与边界校验说明

### 事件类型化（P1 第一阶段）

- 新增 `bot/core/events.py`：`V12Event` / `V11Event` TypedDict 契约、只读 `EventView`（字段默认值集中一处）、`validate_v12_event()` 结构校验；事件在运行时仍是同一个 dict，零拷贝、零行为变化
- `MessageDispatcher.dispatch` / `_parse_message` / `_run_event_matchers` 改用 `EventView` 读取字段，消除两处重复的 `event.get(key, default)`；传给 SDK `MessageContext.from_v12_event` 与插件 `permission/rule.check` 的仍是原始 event 对象
- **边界说明**：未在内部链路强制校验或替换事件对象 —— `MessageContext` 与插件 API 由 Plugins-SDK 以 dict 定义，替换会破坏插件兼容；未知事件继续原样透传。ARCHITECTURE.md 补充事件契约层说明
- 新增 19 项契约测试（视图默认值对齐原 `.get` 语义、v12 结构校验、P0 黄金快照样本满足契约、Dispatcher 双模路径回归）；全量 699 项测试，覆盖率 63.29%，新模块 100% 覆盖

### Added

- README 新增「合规声明」：明确本项目不含任何对 QQ / 腾讯客户端或通信协议的逆向工程、破解、客户端注入或模拟登录，仅通过公开的 OneBot 11/12 标准接口与 Telegram Bot API 接入，并说明商标关联性与使用者责任
- README 新增「近期开发计划」：QQ 机器人官方接入（QQ 开放平台官方 API 适配器）、去冗余瘦身（精简依赖与重复实现、压缩分发体积）
- LICENSE 依 GPLv3 第 7 条添加三项附加条款：保留声明、修改版须改名、不得暗示背书；README / CONTRIBUTING / Web 关于页与 pyproject 注释同步说明（包元数据仍为 SPDX `GPL-3.0-or-later`）
- **P0 行为锁定（重构前置）**：新增 62 项特征测试与契约测试，覆盖此前 0% 的 `composition.py` / `scheduler.py` / `filter.py`、CQ 码与 v11→v12 事件翻译黄金快照、以及 CE 协议层薄转发与 Plugins-SDK 导出面的跨仓库契约；全量测试 618 → 680 项，覆盖率 60.56% → 62.89%

### Changed

- 全仓文档全面核对：校准版本示例、Node / Electron 版本要求，并同步 SDK 仓库中关于主项目依赖状态、历史 Release 用途的过时表述
- **覆盖率门槛只升不降**：全局 `--cov-fail-under` 50% → 62%（实测 62.89%），CI 的 `bot/llm` 目录门槛 70% → 74%（实测 76%）

### 去冗余瘦身（首轮）

- **子进程控制流去重**：`bot/plugin/installer.py`、`bot/plugin/market.py`、`bot/plugin/deps.py` 各有一份 `create_subprocess_exec` + `wait_for` + 超时 kill 模板，收敛到 `bot/plugin/_proc.py` 新增的 `run_command()` / `CommandResult`（支持自定义 timeout）；三处各自保留原有的「返回 False」与「抛 MarketError」策略，行为不变
- **CQ 序列化去重**：`bot/core/message.py` 里 dict 段与 `MessageSegment` 各自实现一遍的 CQ 码构造合并为 `_cq_serialize()`；text 段输出纯文本的特判仍留在 dict 路径，`MessageSegment.__str__` 行为不变
- `qingci-bot-ce.spec` 的 `excludes` 从 4 项扩到 11 项（IPython / scipy / sklearn / torch 等），防止开发机上误装的大包被 PyInstaller 收进产物
- `bot/plugin/ssrf.py` 覆写 `redirect_request` 时未使用的 `fp` / `newurl` 改名为 `_fp` / `_newurl`，明确表达「签名所需但刻意不用」
- **依赖审计结论（无可删项）**：18 个运行时依赖逐一核实 —— `aiosqlite` 由 `sqlite+aiosqlite:///` 连接串动态加载、`filelock` 是防止间接依赖降级到 3.x 的安全钉子、`websockets` 是 `uvicorn[standard]` / aiocqhttp 的传递依赖且刚放宽过 `<18` 上界，其余 15 个均有直接 import；`LLMManager.chat(user_name=...)` 虽无实现读取但被测试与外部调用方使用，保留以维持兼容。Docker 运行镜像已由 `.dockerignore` 排除测试 / 文档 / 前端源码，未改动以免改变 `app_root()` 的路径行为

## \[1.19.2] - 2026-11-11（前端工具链 major 升级）

无新增功能与运行时逻辑变更；本次为前端依赖与构建工具链升级。

### Changed

- **前端工具链 major 升级**：pinia 2→4、vue-router 4→5、vite 6→8、@vitejs/plugin-vue 5→6、eslint 8→10、eslint-plugin-vue 9→10、jsdom 26→31；`web/package-lock.json` 重新生成（旧锁文件残留的 eslint-plugin-vue 9 会让 npm 解析冲突）
- ESLint 迁移到 flat config：`.eslintrc.cjs` → `eslint.config.js`，新增 `@eslint/js` / `globals` 依赖，`lint` 脚本去掉已废弃的 `--ext`；规则集与旧配置等价，`no-unused-vars` 显式维持 ESLint 8 的 `caughtErrors: 'none'` 行为
- `ci-web.yml` 的 Node 从 20 升到 22（与 ci-desktop / release 统一，满足 vite 8 / ESLint 10 / jsdom 31 的引擎要求）
- `request.js` 重新抛错时带上 `cause`，满足 ESLint 10 新增的 `preserve-caught-error` 规则；`ChatConfig.vue` 修正 3 处属性顺序
- **环境要求文档校准**：Web UI 构建的 Node 要求从 18+ 更正为 22+，各处「Electron 44」更新为实际使用的 45.2.x（CHANGELOG 历史条目保持原样）

## \[1.19.1] - 2026-11-11（SDK 分发切换与依赖更新）

无新增功能与运行时逻辑变更；本次为分发链路调整与依赖更新。

### Changed

- **插件 SDK 依赖改为官方 PyPI**：`qingci-plugin-sdk` 从 GitHub Release wheel 直接 URL（`v1.15.1`）改为 PyPI 固定版本 `==1.15.2`，`uv.lock` 重新锁定；CI / Docker / 源码安装统一走默认索引，不再需要访问 github.com 下载 SDK
- CI 的 SDK 版本校验与锁文件来源检查改为按 PyPI 依赖校验；pip-audit 不再剔除 SDK（它已是公开包）
- 同步更新 README / CONTRIBUTING / 规范文档 / 打包注释中关于 SDK 安装与升级的说明
- **依赖更新**：`websockets` 上界放宽到 `<18`；`ruff` 升到 0.17.3 并同步 pre-commit 钩子；前端 vue / prettier / vitest 小版本更新；桌面壳 electron 从 44.9.1 升到 45.2.3（major），adm-zip / electron-builder 同步更新
- `.gitignore` 补上实际使用的 `.workbuddy/` 目录（原规则名 `.workbuddy-ai/` 未生效）

## \[1.19.0] - 2026-10-24（停止支持 Python 3.10）

### Breaking

- **不再支持 Python 3.10**：`requires-python` 改为 `>=3.11`，`install.sh` 的解释器发现列表不再尝试 `python3.10`，CI 兼容矩阵去掉 3.10。**仍在使用 3.10 的用户升级后会无法启动**，请先升级解释器到 3.11+。原因：`filelock` 的修复版 4.2.1（修 3 个 CVE）要求 Python ≥3.11，3.10 上没有任何可用修复，只能带着已知漏洞运行

### Changed

- **移除审计中的 CVE 豁免**：3.10 分支取消后，`filelock` 在全部 Python 版本上都解析到 4.2.4，此前为 3.10 加的 3 条 `--ignore-vuln` 已删除，审计恢复为「零豁免」

- **ruff `target-version` 升到 `py311`**：3.10 支持移除后 `target-version` 仍是 `py310` 的遗留值。升上去触发 34 处 UP 规则改写，均为等价替换、无运行时行为变化：`datetime.timezone.utc` → `datetime.UTC`（18 处）、`asyncio.TimeoutError` → 内置 `TimeoutError`（16 处，3.11 起两者是同一对象）、`ServiceLifetime(str, Enum)` → `ServiceLifetime(StrEnum)`（1 处，全项目只用成员比较与 `.value`，不依赖 `str()` 表示）

### Docs

- **文档审计修正**：统一修正过时表述——README 的 SDK 版本（1.13.9 → 1.15.0）、`install.sh` 解释器要求（3.10 → 3.11）、DeepSeek 示例模型（已停用的 `deepseek-chat` → `deepseek-flash`）、缺失的 `QINGCI_DATA_HOME` 环境变量与 `llm.multimodal` 配置项；SECURITY 的支持版本表（1.16/1.15 → 1.19/1.18）与报告渠道；CODING_STANDARDS 的 `target-version`；PROJECT_STRUCTURE / Dockerfile 中残留的「SDK 是 git 依赖」；PLUGIN_DEV 的桌面打包产物（`portable` → NSIS 安装版 + 绿色 zip）、数据目录位置（不再在安装目录内）、`QINGCI_SDK_GIT_URL`（→ `QINGCI_SDK_INDEX_URL`）与 4 处表格转义反引号
- **ARCHITECTURE 修正断连恢复描述**：原文称 OneBot 11 断连后由本项目「指数退避自动重连」，实际反向 WebSocket 里本项目是服务端、重连由协议端驱动；指数退避（1.5s → 60s）是 Telegram 长轮询客户端的行为，已分别说明

## \[1.18.12] - 2026-10-24（数据目录收口：不再散落在 AppData）

### Fixed

- **除实例数据外，后端解压产物仍落在 `%APPDATA%\qingci-bot-ce-desktop`**：该目录名来自 `package.json` 的 `name`，与产品名不一致，用户会看到「选的数据目录里只有 data，另一堆东西在 AppData」的割裂现象。现：
  ① 显式 `app.setPath("userData")` 指向产品目录 `%APPDATA%\Qingci-Bot CE`（Electron 自身缓存也只落在这里）；
  ② 后端解压产物（数百 MB）改到数据目录下的 `backend/<版本>/`；
  ③ 启动时清理旧版遗留在 `%APPDATA%\qingci-bot-ce-desktopackend` 的解压目录（可重建，释放空间），其余内容不动以免误删

- **`filelock` 升级到 4.2.4（3.32.2 存在 3 个 CVE）**：修复版 4.2.1 要求 Python ≥3.11，而项目仍支持 3.10，该分支只能装到仍有漏洞的 4.1.0。已在 CI 审计中显式豁免这 3 个 CVE 并注明原因——属「无修复可用」，移除 3.10 支持后应删除豁免

## \[1.18.11] - 2026-10-23（修复安装向导与安装包构建）

### Fixed

- **数据目录页点「安装」没有反应**：`IfFileExists "$DataDirValue" +2 0` 的相对跳转算错了——`+2` 从 `IfFileExists` 起算正好落在后面的 `Abort`，于是「目录已存在」这一正常情况反而静默中止了页面，表现为按钮点了没反应。改用 LogicLib 的 `${IfNot} ${FileExists}`，语义明确且不再依赖数行数

- **页面标题显示成上一页的「选定安装位置」**：自定义页没有设置 MUI 标题，界面上标题与内容矛盾。已补 `MUI_HEADER_TEXT`

- **安装包构建失败：数据目录页的代码被卸载器那一遍编译**：electron-builder 会用同一个 `nsis.include` 编译两遍，卸载器那一遍**不定义 `BUILD_UNINSTALLER`、也不加载 MUI2**，导致 `MUI_HEADER_TEXT` 找不到、页面函数无人引用（`-WX` 下告警即失败）。改为把页面的变量与函数**全部放进 `customPageAfterChangeDir` 宏**——该宏只在安装器里展开，卸载器那一遍只看到宏定义，不编译其中内容

### Note

- 1.18.10 因 Windows 安装包构建失败未完整发布（仅上传了 AppImage），该版本与 tag 已撤回，由本版取代

## \[1.18.9] - 2026-10-23（数据目录：安装时创建并校验）

### Fixed

- **数据目录在安装阶段就创建并校验**：此前只在应用启动时才 `mkdir`，用户装完去看目录是空的，会以为选择没生效。现安装向导在离开该页时立即 `CreateDirectory` 并检查结果——盘符不存在或无写权限时当场报错要求重选，而不是等到运行才失败

- **`datadir.txt` 同时写入安装目录**：应用改为**优先读 EXE 同目录**的 `datadir.txt`，其次才是 `%APPDATA%\Qingci-Bot CE\`。EXE 同目录与正在运行的程序必定同处一地，不受用户配置文件差异（如安装器与应用以不同身份运行）影响

- **创建数据目录失败时回退默认目录并告警**：此前失败只记一行日志，用户看到的现象是「选了但没生效」；现在会明确记录 ERROR 并落到默认目录

## \[1.18.8] - 2026-10-23（修复数据目录读取路径不一致）

### Fixed

- **安装时选的数据目录没生效，数据落到隐藏位置**：安装器把选择写入 `%APPDATA%\Qingci-Bot CE\datadir.txt`，而应用却用 `app.getPath("userData")` 去找——该路径取的是 `package.json` 的 `name`（`qingci-bot-ce-desktop`），与产品目录名不同，因此**永远读不到**，回退到 `%APPDATA%\qingci-bot-ce-desktop\data`。现改为固定使用产品目录名 `%APPDATA%\Qingci-Bot CE\datadir.txt`，并在启动时**创建**数据目录（此前选了目录但从未创建，用户会以为选择无效）

- **补齐第二个迁移来源**：1.18.7 把数据写到了 `%APPDATA%\qingci-bot-ce-desktop\data\instances`，现启动时会把它一并迁到选定的数据目录（rename 优先，跨卷复制且保留原目录）

## \[1.18.7] - 2026-10-23（数据目录可选，升级不再丢数据）

### Added

- **安装时可选择数据目录**：安装向导新增一步「选择数据目录」（默认 `%LOCALAPPDATA%\Qingci-Bot CE\data`，可浏览更改、下次升级沿用）。用户数据从此**独立于安装目录**——升级与卸载只清理 `$INSTDIR`，不会碰到数据，从机制上消除「升级丢配置」这一类问题。选择记录在注册表 `HKCU\Software\Qingci-Bot CE` 与 `%APPDATA%\Qingci-Bot CE\datadir.txt`；后端经 `QINGCI_DATA_HOME` 环境变量获知。旧版本留在 EXE 旁的 `instances/` 会在首次启动时自动迁移（同卷 rename，跨卷复制并保留原目录）

### Changed

- **升级时的实例数据暂存改用 rename**：`instances/` 里可能有几百 MB，此前用 `CopyFiles` 逐文件复制，升级时要复制两遍（暂存 + 还原）。现优先 `Rename`（同卷 O(1)），跨卷或目录被占用时才退回复制

### Fixed

- **升级后数据丢失的两层兜底**：① 安装器只有在确认 `instances/` 已恢复出内容后才删除暂存目录，恢复失败时保留 `%TEMP%\qingci-bot-ce-instances`；② 应用启动时若发现数据目录下 `instances` 缺失或为空、而暂存里仍有内容，自动搬回去（在实例探测之前执行）

- **内置 provider 预设的模型名已过期，部分已停用**：`deepseek` 预设指向 `deepseek-chat`，该名称已于 2026-07-22 被官方停用（现行为 V4.1 Flash，模型名 `deepseek-flash`），选该预设会直接调用失败；`claude` 预设仍是 2024 年的 `claude-3-5-sonnet-20241022`（现为 `claude-sonnet-5`），`gemini` 预设仍是 `gemini-1.5-flash`（现为 `gemini-3.8-flash`）。均已按官方文档更新，`config.example.yaml` 同步

## \[1.18.6] - 2026-10-23（多模态图片输入与安装包提速）

### Added

- **多模态图片输入（可开关）**：聊天插件此前把 `ctx.images` 直接传给 LLM，但其中的值是不透明 `file_id`（OneBot 12 / Telegram 均如此），模型读不到。现改为先用 SDK 的 `resolve_images()` 解析成 `http(s)` URL 或 `data:` URI 再发送。新增 `llm.multimodal` 配置段（`enabled` 默认关闭、`max_images`、`max_bytes`、`timeout`），Web UI「LLM 配置」页提供开关。默认关闭是因为多数纯文本模型收到图片内容会直接报错；图片超限或无法解析时自动跳过，按纯文本回复

### Changed

- **安装包改为后端单归档，显著缩短安装耗时**：此前后端 PyInstaller onedir 作为散文件随包分发（数千个文件），NSIS 逐个落盘 + 杀毒软件逐个扫描，安装需数分钟。现由 `scripts/pack_backend.py` 打成单个 `backend.zip`（ZIP_STORED，外层安装包仍会压缩），安装阶段只写 1 个大文件，解压推迟到首次启动（显示启动页，一次性），并按版本目录管理、升级后自动清理旧版本
- **插件 SDK 升级 v1.14.0 → v1.15.0**：新增 `media` 模块（`resolve_image` / `resolve_images`），把平台图片引用换成模型可读地址。零运行时依赖，只解析不下载；支持 URL / `data:` 直通、`base64://` 解码、本地文件编码、平台 `get_image` / `get_file` 换取

## \[1.18.5] - 2026-10-23（插件 SDK 升级与索引工程化）

### Changed

- **插件 SDK 升级 v1.13.9 → v1.14.0**：新增弃用钩子告警（插件覆写 `on_message` / `on_notice` / `on_request` 时加载期记录 WARNING，计划 2.0 移除）、Python 3.14 纳入支持范围、测试与文档补强（覆盖率 92% → 96.5%）。主项目同步 `pyproject.toml` / `build.bat` / `build-linux.sh` 与 `uv.lock`

### Fixed

- **私有索引迁移后 `uv.lock` 的 wheel URL 失效**：索引侧改用内容寻址路径（`/packages/<hash 前两位>/<sha256>/<文件名>`），旧路径 `/packages/<文件名>` 直接 404，全新安装（`uv sync --locked`）会失败。已重新锁定到新 URL（sha256 未变，仍是同一份产物）

- **上传端点更正为后台域名**：索引的安装地址与上传地址不同——安装走 `https://pypi.luoqingciya.cn/simple`，上传走 `https://admin.pypi.luoqingciya.cn/legacy/`（Twine 协议：用户名任意、密码为令牌）。`publish-url` 已按后者配置

- **安装脚本在私有索引开启回源代理后耗时暴增**：`install.sh` 给整棵依赖树加了 `--extra-index-url 私有索引`，而 pip 会为**每个包**向所有索引各查一次；索引改为中转代理后每次查询都要回源上游，海外环境（CI）逐个超时重试，一次安装从 1 分钟变成 22 分钟（49 次 `ReadTimeoutError`）。现改为两步安装——先从私有索引单独装 SDK，再用默认索引装项目（已满足的固定版本不再被查询），`Dockerfile` 与发布流水线同步改造。实测 pip 与 uv 都会跳过已满足的固定版本

## \[1.18.4] - 2026-10-21（修复升级丢配置）

### Fixed

- **升级安装不再丢失配置与数据**：用户数据（`instances/<name>/{config.yaml,data,plugins}`）由桌面壳放在 EXE 旁，即 `$INSTDIR` 内部；而 electron-builder 的 NSIS 卸载器在升级时会把整个 `$INSTDIR` 改名后递归删除，导致升级即清空全部实例。现通过自定义 NSIS 脚本（`desktop/electron/build/installer.nsh`）在升级流程中把 `instances/` 暂存到 `%TEMP%\qingci-bot-ce-instances`，新文件装完后再还原。仅对升级生效，主动卸载仍按原行为清除数据

## \[1.18.3] - 2026-10-21（插件 SDK 改私有索引分发）

### Changed

- **插件 SDK 改为私有索引分发**：`qingci-plugin-sdk` 由 `git+https://gitee.com/...@v1.13.9` 改为 `qingci-plugin-sdk==1.13.9`，源由 `[[tool.uv.index]]`（`https://pypi.luoqingciya.cn/simple`，pypiserver）配合 `[tool.uv.sources]` 显式绑定。收益：不再 clone + 本地构建，安装直接取 wheel；`uv.lock` 记录 wheel URL 与 SHA256，完整性可校验；同时消除了 Gitee 429 这一历史不稳定点

- **移除两处 git 分发时代的兜底**：`build.bat` 的 `QINGCI_SDK_GIT_URL` 覆盖逻辑改为 `QINGCI_SDK_INDEX_URL`（索引地址可覆盖）；`Dockerfile` 里用 `sed` 把 Gitee 改写成 GitHub 的 hack 已删除，改为 `--index-url` + `--extra-index-url`，索引地址可用 `--build-arg SDK_INDEX_URL=...` 覆盖

- **`PLUGIN_DEV.md` 补「会话阶梯（多轮交互）」小节**：此前 1700 行文档里只有字段表一行提到 `ctx.session`，`pause` / `finish` / `reject` 的用法没有任何示例。同时把该字段的类型标注修正为 `Session | None`（原标 `Session`，照抄会漏判空而在类型检查下报错）

- **`ARCHITECTURE.md` 修正协议层转发路径**：原文写「`bot/core/dispatcher.py` 中的 `MessageContext` 为薄转发」，实际早已迁到 `bot/plugin/protocol/context.py`；一并补全 `protocol/` 下的转发清单

### Added

- **`tests/test_docs.py`（45 例）**：校验 `README` / `PLUGIN_DEV` / `ARCHITECTURE` / `CONTRIBUTING` / `SECURITY` / `docs/*` 中全部 python 代码块的语法与导入符号。首次运行即抓出 `PLUGIN_DEV.md` 中一处被误写进引用块的代码块（每行带 `>` 前缀，无法解析）

### Fixed

- **`certifi` 2026.7.22 → 2026.10.19（PYSEC-2026-4320）**：依赖审计在修复审计流程后首次正常工作，查出 CA 证书包存在已知漏洞。`certifi` 是 httpx / requests 的传递依赖，仅升级该包

- **`build-linux.sh` 的 SDK 版本漂移**：该文件仍钉在 v1.13.7（此前几次 SDK 升级均遗漏），Linux 构建会装到旧版协议层。已改为与 `build.bat` 一致的索引安装

- **`uv.lock` 含第三方镜像源**：锁文件此前在配置了清华镜像的机器上生成，138 个包指向镜像地址，CI 用官方源解析时判定锁文件过期而全量失败。已用 `uv lock --default-index https://pypi.org/simple` 重新生成（版本未变，仅换来源），并新增 CI 检查拦截非官方索引

## \[1.18.2] - 2026-10-20（插件 SDK 升级）

### Changed

- **插件 SDK v1.13.7 → v1.13.9**：三处同步（`pyproject.toml` 的 git tag、`build.bat` 的 echo 与安装命令、`uv.lock`）。SDK 两版合计含 4 个 P0 修复（限流表误淘汰他人、v12 `sub_type` 丢失、`PluginBase.require` 跨插件共享、模块级收集器嵌套覆盖）、`py.typed` 类型标记，以及一批下游类型体验修复（注入项 `object | None` → `Any | None`、`Session` 支持跨轮动态属性、`MessageEditedEvent` 补入 `events.__all__`）

- **`bot/plugin/protocol/events.py` 导出面 16 → 27 项**：`__all__` 此前是手工维护的子集，`FriendPokeNotice` / `GroupLuckyKingNotice` / `GroupHonorChangeNotice` / `GroupCardNotice` / `GroupEssenceNotice` / `GroupSignInNotice` / `MessageEditedEvent` 与 `parse_v12_event` / `translate_v11_event` / `detail_type_to_notice_type` / `notice_type_to_detail_type` 虽能经星号导入取到，但 `from ...events import *` 的调用方拿不到。文件头已写明「必须与 SDK `__all__` 保持一致」的维护约定

- **mypy 覆盖范围补上 `plugins/`**：模板是用户复制的第一份代码，此前只检查 `api/bot/desktop`，导致 `plugins/_template` 在 `py.typed` 下有 2 处类型错误无人发现（`ctx.session` 未判空、`_on_group_notice` 标注 `-> str` 却返回 `None`）。两处已修，并把 `plugins` 纳入 CI 的类型检查

### Fixed

- **v12 事件以字符串下发 ID 时会话键分裂**：SDK 将 `MessageContext.user_id` / `group_id` 标为 `str | int`（部分 OneBot 12 实现端以字符串下发），而 v11 解析路径已用 `_safe_int` 归一化。若 v12 路径不归一化，同一用户经不同协议端进入时会形成 `123` 与 `"123"` 两个会话键，且字符串 ID 会传给形参为 `int` 的发送接口。现于会话预取与回复目标处统一归一化，并补 3 条回归测试（`tests/test_v12_id_normalization.py`）

## \[1.18.1] - 2026-10-20（桌面壳依赖升级）

### Changed

- **Electron 33 → 44 / electron-builder 25 → 26**：桌面壳升级到当前版本线。连带处理三处 Dependabot 无法自动完成的适配——
  ① Electron 44 要求 Node ≥22.12，CI 的 `ci-desktop.yml` 与发布流水线的 Windows/Linux 作业 Node 由 20 抬到 22（README / CONTRIBUTING 的环境要求同步）；
  ② Electron 44 取消了包内 postinstall，二进制改为首次 `require('electron')` 时惰性下载，`allowScripts` 由钉死 `electron@33.4.11` 改为不钉版本的 `"electron": true`，避免每次升级都要手改；
  ③ 逐项核对主进程 API 面（`loadFile` / `loadURL` / `contextBridge` / `ipcRenderer` / `Tray` / `Menu` / `nativeImage` / `app.*`），无 Electron 34~44 期间移除的接口

## \[1.18.0] - 2026-10-20（性能、可观测性与工程化收口）

### Changed

- **插件安装职责拆分为独立模块**：`bot/plugin/installer.py`（`PluginInstaller`）承接来源拉取、归档安全解压、目录原子落位与卸载清理，`bot/plugin/manager.py` 从 1746 行降至 1334 行，`PluginManager.install/remove` 改为薄委托（对外 API 与行为不变）。安全约束（SSRF 白名单、归档炸弹上限、Zip Slip 预检、插件名穿越校验）集中在该模块

- **CI 依赖安装改用 `uv sync --locked`**：此前用 `pip install -e ".[dev]"`，`uv.lock` 在 CI 完全未生效——CI 实际解析结果可与开发者锁定版本不同，并随上游发版静默漂移。同时重新生成锁文件（仅清理 PyWebView 时代遗留的 `pywebview`/`pystray`/`pythonnet`/`pyobjc*` 等 15 个无用条目，无依赖版本变动）

- **新增 Python 3.10 / 3.11 兼容矩阵**：`requires-python` 声明 `>=3.10` 但此前只在 3.12 验证，一旦引入高版本专属语法会 CI 全绿而低版本用户崩溃。已在 3.10 实测全量测试通过

- **前端引入 Vitest 单元测试**：覆盖 API 请求层（鉴权头注入 / 401 跳转 / 错误消息优先级）、全局 store（派生状态 / 日志环形上限 / 轮询失败保留状态）与 toast composable，共 26 项，接入 CI `frontend` job

- **核心依赖补齐主版本上界**：`litellm<2`、`fastapi<1`、`sqlmodel<1`、`sqlalchemy<3` 等，保护「用户按 pyproject 直接 pip install」场景不被上游跨主版本破坏；CI/开发仍由 `uv.lock` 精确锁定

- **消息落库改为 write-behind 批量提交**：`Database.record_message` 入队即返回，后台任务按「50 条阈值 / 200ms 窗口」合并为一次批量事务（`bot/db/write_buffer.py`）。此前分发主链路对每条入站消息 `await save_messages_batch([单条])`，等价每条消息一次 SQLite 提交，写锁串行化的延迟直接叠加到消息处理延迟上。队列超上限丢弃并计数告警、批量写失败仅记录异常不重试、`Database.close()` 停机前 flush 残留

- **事件并发上限下沉为配置**：`bot.event_concurrency`（默认 16）与 `bot.max_pending_events`（默认 128）替代原 `bot/core/bot.py` 模块常量，便于按 CPU / LLM 并发能力与群规模调优；非法值（0 / 负数）由 Pydantic 校验拒绝，避免信号量 0 永久阻塞

- **HTTP 响应启用 GZip 压缩**：`GZipMiddleware`（`minimum_size=1024`）。WebUI 的 `index` 产物约 123KB、视图 chunk 8~25KB，此前未压缩传输，局域网/远程访问首屏明显偏慢

- **启动期迁移漂移检测可跳过**：`_alembic_check` 支持 `QINGCI_SKIP_MIGRATION_CHECK=1` 跳过；缺少 `alembic.ini`（PyInstaller 打包形态）时降为 debug 日志，不再每次启动刷一条误导性 WARN

- **Docker 构建上下文收敛**：`.dockerignore` 排除 `tests` / `docs` / `.github` / `scripts` / `desktop/electron` / 前端源码等运行期不读取的路径；builder 阶段改用 uv 安装依赖（`--prefix` 布局与 pip 一致，镜像结构不变）

### Added

- **Prometheus 指标端点 `GET /api/metrics`**：导出运行状态、事件积压与丢弃计数、消息写入缓冲积压、插件数、按 `plugin`/`matcher` 细分的调用量/错误量/慢调用/平均耗时。零依赖手写文本格式，**不查数据库**，可安全按 15s 抓取；与其他管理接口同样受 `api_key` 保护

- **Dependabot 配置**：Python（pyproject + uv.lock）、Web 前端、Electron 壳、GitHub Actions 四类依赖的周期性更新；次版本/补丁合并为单个 PR，主版本单独成 PR 以便人工放宽上界并回归

- **CI 依赖安全扫描**：新增 `audit` job 运行 `pip-audit`。初始为只报告不阻断（`continue-on-error`），待存量 CVE 人工 triage 后再提升为阻断

### Fixed

- **版本脚本漏覆盖 Electron 壳，导致安装包版本号落后一版**：`scripts/bump_version.py` 只同步 pyproject / bot / web 四处，`desktop/electron/package.json` 未纳入——electron-builder 据此命名产物，v1.18.0 的 `Setup-x64.exe`、`win.zip`、`.AppImage` 全部被命名成 1.17.3。现已纳入该文件与其 package-lock，且脚本在检测到版本漂移时不再直接中止（否则无法靠一次升级自愈）

- **CI 触发范围收窄，消除依赖升级刷屏**：`push` 事件从 `branches: ["**"]` 收为 `["main"]`——此前 Dependabot 分支既跑 push 又跑 pull_request，同一提交触发两遍完整流水线（首次启用 Dependabot 时 12 个 PR → 24 次运行）。同时按路径拆分为 `ci.yml`（Python）/ `ci-web.yml`（前端）/ `ci-desktop.yml`（桌面壳），Web 依赖升级不再连带跑 docker build、install.sh 冒烟与 3.10/3.11 矩阵

- **Dependabot 分组降噪**：每个生态按「minor+patch」与「major」各合并为一个 PR，PR 上限压到 2；Python 主版本更新完全交给人工（pyproject 上界策略要求人工放宽并回归），避免自动提「把 `<2` 改成 `<3`」这类不可直接合并的 PR

- **Release 的 Windows 打包步骤未真正执行脚本**：`working-directory` + 绝对路径 `call` 的组合下 `build-electron.bat` 未被调用却以 exit 0 结束，直到「Upload release assets」才因 `dist\electron` 缺失报错。改为从仓库根执行并显式校验产物存在

- **`.dockerignore` 的 `dist` 规则误排除 `web/dist`**：Docker 忽略规则未锚定根目录时会匹配任意层级，导致 WebUI 构建产物从不进入镜像（容器内始终显示"Web UI 未构建"）。改为 `/dist`、`/build` 锚定根目录

- **静默吞异常留痕**：插件配置 Schema 导出失败、向量库文档列表读取失败两处降级路径补 `logger.debug(exc_info=True)`；`CONTRIBUTING.md` 明确"降级路径必须留痕"的约定（日志系统与资源清理路径除外）

### Security

- **依赖漏洞清零**：`pip-audit` 首次扫描报告 24 个漏洞（7 个包），已升级 `aiohttp` 3.14.5、`litellm` 1.96.2、`mcp` 1.30.0、`multidict` 7.1.0、`pyjwt` 2.15.1、`urllib3` 2.8.0、`werkzeug` 3.1.9，复扫为 0。litellm 精确锁定到该公告的修复版本（不跨到 1.106，避免引入 botocore 等 AWS 依赖）

- **`jsdom` 固定为 26.x**：jsdom 30 要求 Node ≥22，会让 Node 18/20 的开发者在 `npm test` 时撞上 undici 的 zstd 解压错误；26.x 支持 Node ≥18，与 README 的环境要求一致

### Performance

- **RAG 关键词检索改 top-k 选取**：`KeywordKnowledgeStore.search` 用 `heapq.nlargest` 替代「全量打分 + 全排序」（O(n log n) → O(n log k)）；`KnowledgeStore.search_async` / `reload_async` 的 keyword 分支走 `run_cpu` 线程池卸载，知识库规模增长时不再阻塞事件循环

### Removed

- **`messages` 表冗余 `group_id` 单列索引**：复合索引 `ix_messages_group_id_created_at` 的最左前缀已完整覆盖按群查询，单列索引纯属高频写表的写放大。迁移 `b7c1d9e4f2a8` 负责 drop（含 downgrade 回滚）

## \[1.17.3] - 2026-09-01（数据目录跟随可执行目录）

### Changed

- **数据目录跟随可执行目录**：移除打包形态下 `QINGCI_USER_DATA` 对 `%APPDATA%\Qingci-Bot-CE` 的实例/数据重定向，安装版与绿色解压版统一随 EXE 目录 `instances\<name>\` 自包含分发（DB/日志/插件数据），便于整体拷贝迁移；绿色解压版请放固定目录后运行，避免解压到系统临时目录导致数据丢失。壳主进程日志随实例写 `instances\<name>\data\logs\electron.log`

## \[1.17.0] - 2026-09-01（Electron + Python 混合架构桌面端）

### Changed

- **桌面 UI 迁移到 Electron + Python 混合架构（替代 PyWebView）**：Electron 桌面壳 spawn Python 后端（`main.py --backend`），就绪时经标准输出 `\x1eQINGCI_READY <port>\x1e` 上报端口，壳加载后端 HTTP 提供的 Web UI

- **桌面能力迁至 Electron 侧**：系统托盘、按 data-dir 的单实例锁与聚焦、启动画面、关闭驻留后台、退出/重载全部由 Electron 承担；Python 仅做内嵌后端

- **实例切换/改名由 Electron 接管**：后端按需打印机器可读 `QINGCI_RELAUNCH <json>` 信号，Electron 终止当前后端并按目标参数重新拉起，壳进程不退出（丝滑切换）

- **移除 PyWebView 模式**：删除 pywebview / pystray / pillow 依赖及 `--desktop` / `desktop/app.py` / `tray.py` / `splash.py` 相关实现

- **新增 Electron 打包链路**：`build-electron.ps1` + electron-builder（安装版 Setup.exe + 绿色解压 zip，内嵌 Python 后端 onedir 为 extraResources/backend）；新增 CI `electron` 校验 job

## \[1.16.10] - 2026-08-23（OneBot 12 协议符合度与 Telegram 转换修复）

### Fixed

- **Telegram** **`message_edited`** **事件补编辑时间（P2·D1）**：`_normalize_edited` 的 `time` 原写死为 0、丢失编辑时间；现改用 `edit_date`，依赖 time 的逻辑不再失真

- **`callback_query`** **事件补触发时间（P3·D2）**：`time` 沿附带消息的 `date`，纯 inline（无 message）时保持 0

- **Telegram** **`sender`** **展示名合并姓/名（P3·D3）**：`nickname`/`card` 原仅取 `first_name`，现合并 `first_name + last_name`，`username` 单独保留

### Added

- **Telegram 多图媒体组（MediaGroup，P3·D4）**：`_send_media` 在多条 image/video 且均可参数直传时走 `sendMediaGroup`（caption 仅附首条媒体）；含本地/base64 上传或 voice/record 时降级逐条发送

- **OneBot 12 严格** **`self`** **对象兼容（P2·B1）**：`onebot12._on_event` 在扁平 `self_id` 缺失时回退读 `self.user_id` 并向后透传扁平字段（SDK v1.13.6 的 `from_v12_event` 亦同步回退）

### Changed

- **文档标注 self\_id 扁平约定与点分动作名依赖**：`ARCHITECTURE.md` 事件模型节与 `README §5.2` 说明「self\_id 为扁平约定、缺失回退 self.user\_id」及「群管动作依赖实现端支持 `group.*` 点分命名空间」

- 新增 6 项平台单测（edit\_date / callback time / sender 展示名 / MediaGroup 直传与降级）；CE 单测 500/500、覆盖率 59.1%，ruff / mypy 干净

## \[1.16.9] - 2026-08-22（help 长文本渲染成图片 + 锁定 SDK v1.13.5）

### Added

- **`/help`** **渲染成图片（方案 F，主链路）**：命令列表由纯文本改为 HTML → PNG 图片（复用 `bot.html_renderer`），不再受 QQ/TG 单条消息字数硬上限（2000/4096）约束，命令再多也不被"腰斩"。按插件拆图：单图高度超预算自动拆多张，单插件命令过多时内部再拆子图；渲染产物为临时文件并延迟清理（300s）。渲染能力不可用/失败时回退纯文本，绝不开天窗

- **`/help <插件名|分类|命令>`** **参数筛选（方案 A）**：按目标过滤后输出，既是缩小图片内容，也提供可复制的文字详情，弥补"图片内命令名不可复制"短板；未命中提示"未找到相关命令"

- **`hidden_in_help`** **可见性标注（方案 E）**：`on_command(hidden_in_help=True)` 注册的内部/调试命令不再出现在 `/help` 列表（配套 SDK v1.13.5）

- **命令别名展示（P3）**：`/help` 文本与图片均展示命令别名（`meta["aliases"]`，SDK v1.13.5 起记录）

### Changed

- **文本兜底折叠（方案 C）**：渲染不可用时纯文本输出，命令行数超过阈值（40）折叠为仅命令名并提示用 `/help <插件名>` 查看单个插件

- **删除"支持分类筛选"虚假注释**：`_cmd_help` 现实际支持按插件名/分类/命令名筛选；模块注释澄清 help `priority=1` 高优先级可能抢占同名命令的风险

- **锁定插件 SDK 至 v1.13.5**：pyproject.toml / build.ps1 / uv.lock 三处同步（SDK 新增 `on_command.hidden_in_help` 参数与 `meta["aliases"]`）

- 新增 11 项 help 单测（渲染段结构 / 文本兜底 / 筛选 / hidden 过滤 / 别名 / 折叠 / 拆图 / escape 防注入 / 临时文件清理）

## \[1.16.8] - 2026-08-22（插件卸载语义：仅卸载 / 彻底删除）

### Added

- **插件「彻底删除（purge）」语义**：`DELETE /api/plugin/{name}?purge=true` 在卸载后一并删除插件数据目录（`data_root()/plugins/<name>/`）、第三方依赖（`data_root()/deps/<name>/`）、安装标记（`.installed/<name>.hash`），并从 `sys.path` 移除注入项（`bot/plugin/deps.py::cleanup_dependencies`，while 幂等）；默认（无参数）仍只删代码目录、保留数据与依赖

- **前端「彻底删除」入口**：插件列表新增「彻底删除」按钮（红色、二次确认文案「操作不可恢复」）；「卸载」与市场卸载均增加确认对话框，明确「保留数据与依赖」

### Fixed

- **实例模式下代码目录与数据目录重合时默认不删文件（P1）**：`PluginManager.remove` 现计算 `code_and_data_merge`（`plugins_dir()/name` 与 `data_root()/plugins/<name>` 解析后相等，如 `--data-dir` 指向实例目录时），重合时默认仅卸载不删文件，防止连带删除插件数据；需彻底删除必须显式 `purge=true`

- **依赖目录与安装标记从不清理（P2）**：purge 前清理 `deps/<name>/`、`.installed/<name>.hash` 与 `sys.path` 注入条目，避免磁盘孤岛与进程内残留

### Changed

- `remove(name)` 签名增加 `purge: bool = False` 关键字参数（默认行为不变：卸载 + 删代码目录）

- 卸载 API 审计记录包含 `purge` 标记，响应新增 `"purged"` 字段

- **文档同步**：`PLUGIN_DEV.md` 数据目录 / 依赖段落与插件管理 API 表、`README.md` 插件系统/Web UI 特性、Plugins-SDK `README.md` 与 `base.py::data_dir` docstring 统一为「默认保留、purge 才删」语义

## \[1.16.7] - 2026-08-22（系统级备份下载/恢复）

### Added

- **数据库备份可下载**：新增 `GET /api/backup/db/download?filename=`，鉴权 + 文件名白名单（仅 `qingci-bot_*.db`）防路径穿越；设置页「数据管理」在备份成功后出现「下载备份」按钮

- **数据库在线恢复**：新增 `POST /api/backup/restore`（multipart 上传 .db）——SQLite 完整性校验（`PRAGMA integrity_check`）→ 自动备份当前库 → `dispose_engine` 释放连接池 → 原子替换主库；设置页新增「从备份恢复数据库」上传区（恢复前确认 + 成功后提示刷新）

### Security

- 备份下载/恢复均经 `require_auth` 鉴权，并记录审计（`db_backup_download` / `db_restore`）

## \[1.16.6] - 2026-08-22（锁定插件 SDK v1.13.4）

### Changed

- **锁定插件 SDK 至 v1.13.4**：pyproject.toml / build.ps1 / uv.lock 三处由 `@v1.13.2` 同步升级到 `@v1.13.4`（SDK 跨协议一致性 + 代码审阅修复），构建与 CI 可复现

- **测试适配** **`on_startswith`** **剥离前导** **`/`**：SDK 前缀规则与 command 对齐（`/天气` 触发 `on_startswith("天气")`），`tests/test_rule.py::test_chained` 组合前缀改用 `!`/`#`

## \[1.16.5] - 2026-08-22（跨协议一致性修复）

### Fixed

- **`call_api`** **动作命名空间三端不统一（P1）**：`onebot12.call_api` 此前裸 JSON-RPC 透传，`_api_action` 映射只对基类便捷方法生效——插件直接 `call_api("set_group_kick")` 在 OB12 上因动作名未映射而失败。现 `call_api` 先经 `_api_action` 映射（v11 便捷动作名 → v12 点分命名空间），OB11/OB12 以 v11 动作名调用行为一致

- **Telegram 群管/成员动作透传成小写方法名 404（P1）**：`set_group_*`、`get_group_member_*` 等此前被透传为 Telegram 小写方法名直接 404（晦涩错误）。现对无对应能力的前缀动作明确抛 `NotImplementedError("Telegram 不支持 OneBot 动作: X")`

- **reply 段非数字** **`message_id`** **在 Telegram 引用错位/丢失（P2）**：OB12 字符串 id / `gen-` 派生 id 此前 `int()` 解析失败回落 `0`，可能误引用消息 0。现非数字 id 静默丢弃引用（不设置 `reply_to_message_id`）

- **Telegram 私聊** **`sub_type`** **语义注释（P2）**：与 OB11（真实 friend/group/temp/other）/ OB12（无 sub\_type）的差异以注释固化约定，插件统一用 `message_type == "private"` 判断私聊

- **Telegram** **`mention`** **段降级为可见文本（P2）**：与 OB11/12 真实 @ 的差异以注释固化约定（不触发真实通知）

- **Telegram** **`is_at_bot`** **死代码注释对齐（P3）**：说明该提示字段会被 SDK `from_v12_event` 按 `self_id in at_list` 覆盖，勿据此路由

### Changed

- **跨协议动作与能力约定文档化**：`PLUGIN_DEV.md` 新增「跨协议动作与能力约定」一节（发消息用 `send_msg`、`call_api` 经 `_api_action` 映射、Telegram 群管能力缺失、私聊 sub\_type / mention / reply 跨端差异）

## \[1.16.4] - 2026-08-22（插件配置热生效 + 敏感字段脱敏）

### Added

- **插件配置热生效钩子** **`on_config_update`**：`_load_plugin_config` 写入新配置后调用插件同名钩子，WebUI 保存配置免重载即时生效（配合 shiguang 1.0.4 的 M18）。插件可选实现该钩子刷新自身运行期快照，未实现时行为不变

- **插件配置敏感字段脱敏**：`get_config_values` 对 `token` / `secret` / `password` / `api_key` 等字段不回显明文（WebUI 表单显示为空），避免 `pixiv_refresh_token` 等密钥明文回显（M19）

### Fixed

- **配置保存空串误清空密钥**：`update_config` 改为与现有配置合并后写回——敏感字段提交空值时保留已有值，避免「读取脱敏→保存空串」误清空 token/密码（M19）

## \[1.16.3] - 2026-08-21（llm\_tool 单收集栈 + OneBot 便捷方法 + 扩展通知类型化）

### Fixed

- **llm\_tool 双实现致 SDK 路径导入的工具静默丢失**：`bot/plugin/llm_tool.py` 曾是 SDK 的逐字复制（双收集栈）——按官方示例 `from qingci_plugin_sdk import llm_tool` 声明的工具进 SDK 收集栈、CE 收集栈为空，LLM 无法调用。现改为转发 SDK 声明机制（`LlmToolSpec/llm_tool/begin/end`），仅保留 CE 特有 `register_tools`；两条导入路径走同一收集栈

- **on\_load 子指令旧 SDK 静默回归**：命令 matcher 缺 `sub_matchers` 元数据（SDK <1.13.1）时打告警提示升级，不再静默

### Added

- **OneBot 常用群管理动作便捷方法**：`PlatformAdapter` 新增 `set_group_kick` / `set_group_ban` / `set_group_whole_ban` / `set_group_admin` / `set_group_card` / `set_group_name` / `get_group_member_list` / `get_group_member_info`，经 `_api_action` 自动映射平台动作名（v11 保持 `set_*` 命名，OneBot 12 映射为 `group.*` 点分命名），插件无需区分平台

### Changed

- **SDK 依赖锁定 v1.13.2**（扩展通知类型化：红包运气王/荣誉变更/名片/精华/签到/好友戳等 6 个类型化事件类；pyproject / build.ps1 / uv.lock 同步）

## \[1.16.2] - 2026-08-21（子命令修复 + 段数组回复 + SDK 1.13.1）

### Fixed

- **on\_load 运行时注册的 on\_command 子指令不触发**：插件在 `on_load` 内 `self.matchers.append(on_command(..., subcommands=...)(...))` 时，SDK 的子指令 matcher 只进模块级收集器（import 阶段已关闭）而被静默丢弃，父指令又已排除子指令——子命令完全不回复。配合 SDK 1.13.1（子指令 matcher 挂到 `parent.meta["sub_matchers"]`），`PluginManager` 在插件加载时经 `_expand_subcommand_matchers` 按对象 id 去重展开注册（模块级场景不双份），对 `签到管理/排行/我的/商店` 等所有 on\_load 注册子命令的插件生效

- **Matcher handler 返回 v12 段数组被** **`str()`** **化为字典文本**：`dispatcher._to_reply` 对消息事件强制 `str(result)`，handler 返回图片链（`list[dict]`）时用户收到 `[{'type': 'image', ...}]` 原文。现对「全部元素为含 `type` 字段的 dict」的列表原样透传；`bot._send_reply` 群聊前缀拼接支持段数组（reply/mention 后追加段）——`/签到帮助` 等返回段数组的插件恢复图片发送

### Changed

- **SDK 依赖锁定 v1.13.1**：`qingci-plugin-sdk @ git+...@v1.13.1`（含子指令 matcher 挂载修复；`uv.lock` 同步）

## \[1.16.1] - 2026-08-21（插件第三方依赖按插件隔离）

### Changed

- **插件依赖目录按插件隔离**：外部插件第三方依赖由共享的 `data_root()/deps/` 平铺目录改为每插件独立的 `data_root()/deps/<插件名>/` 子目录（`bot/plugin/deps.py`：新增 `deps_root()`、`deps_dir(name)`，`ensure_in_sys_path(name)` 只注入本插件依赖目录）。消除两类风险：① 不同插件声明同名包的不同版本在共享目录互相覆盖（以最后安装者为准）；② 某插件声明的包在 `sys.path` 最前遮蔽框架内置同名包，影响整个进程。无依赖声明的插件不再注入任何 deps 目录（移除隐式共享依赖）。`manager.py` 加载/安装链路同步传插件名；新增 `test_ensure_dependencies_per_plugin_isolation` 覆盖隔离行为

- **文档同步**：`PLUGIN_DEV.md` / `ARCHITECTURE.md` / `docs/PROJECT_STRUCTURE.md` 与 Plugins-SDK README 的依赖路径统一为 `data_root()/deps/<name>/` 并说明隔离语义（卸载不自动清理依赖目录）

## \[1.16.0] - 2026-08-21（运行日志开关交互相馈与关闭计数清空修复）

### Fixed

- **关闭采集后仍"实时推送中"**：前端运行日志页不感知开关、无条件连接 `/api/ws/runlog`；后端 WS 端点与采集开关脱钩，且关闭时环形缓冲中的旧日志不清理——与设置页"关闭后运行日志页无数据"文案矛盾。现关闭 `log.run_log_enabled` 后：`set_run_log_enabled(False)` 即时清空缓冲；运行日志页连接前校验开关，关闭时不建立 WS 连接，状态标签显示"采集已关闭"、空态给出"系统设置 → 日志 可重新开启"提示

- **设置页开关回弹且无"未保存"提示**：`Settings.vue` 各开关为"保存后生效"模式，拨动后不写后端、无任何提示，切走再回来读回旧值（回弹）。新增"有未保存的更改，点击保存设置后生效"提示条，并在保存成功后同步回已保存配置、清除脏标记、提示"已保存并生效"

### Changed

- **禁用 GET 浏览器缓存**：统一 API 请求层（`web/src/api/request.js`）对 GET 请求加 `cache: 'no-store'`，避免保存配置后再次拉取命中浏览器启发式缓存，导致页面回显旧值

## \[1.15.0] - 2026-08-21（运行日志采集入口修复）

### Fixed

- **运行日志页始终无记录**：`bot/logformat.py` 的 `apply_logging_from_config` 使用了错误的相对导入 `from ..config` / `from ..paths`（该模块位于 `bot.logformat`，应指向同级包的 `.config` / `.paths`），触发 `ModuleNotFoundError` 后又被函数外层 `except: pass` 静默吞掉，导致 `configure_logging` 从未执行、`RunLogHandler` 从未挂载——运行日志环形缓冲恒为空，WebUI「运行日志」页没有任何记录。现已改为正确的同级相对导入，启动即正常采集，并把累积历史经 `/api/ws/runlog` 快照推送到 WebUI

## \[1.14.0] - 2026-08-21（内置 uv 依赖安装链 + 打包依赖修复）

### Added

- **内置 uv 依赖安装链**：打包（EXE）模式下插件第三方依赖优先通过随产物的 `uv` 子进程安装（`bot/plugin/deps.py` 按 `sys._MEIPASS` 定位），缺失时回退内嵌 pip；构建时 `uv.exe` 由 spec 作为数据文件进入 `_internal`，安装更快速、残留更少

### Fixed

- **打包模式插件依赖无法自动安装**：uv 管理的构建 venv 默认不带 pip，导致 `collect_all('pip')` 收集为空、EXE 内无 pip；现在 build.ps1 构建前用 `uv pip install` 注入 pip 或内置 uv，确保打包产物具备依赖安装能力

## \[1.13.0] - 2026-08-21（问题诊断报告 CE-1\~CE-7 + shiguang-1 修复落地）

### Added

- **运行日志功能（CE-2）**：新增 `/api/ws/runlog` 端点（复用 WS 鉴权 + 连接池扇出，连接即回发环形缓冲快照）与 `RunLogHandler` 环形缓冲采集器；WebUI 新增「运行日志」页（`RuntimeLog.vue`，实时查看 + 级别过滤 + 自动滚动）；设置页新增 `log.run_log_enabled` 开关（默认开，关闭后运行日志页无数据），配置变更即时生效无需重启

- **框架级消息记录/广播（CE-1）**：`Dispatcher` 新增 `_record_incoming_message`，对所有进入分发链的用户消息统一写库 + WS 实时广播；新增 `log.record_all_messages` 开关（默认开）。内置 chat 插件只记录 LLM 助手回复——消息日志页由"仅 LLM 对话"变为"全量消息"

- **群组配置删除（CE-5）**：补 `Database.delete_group_config` + `DELETE /api/group/{group_id}` 端点（含审计埋点 + chat 群配置缓存失效）+ `GroupConfig.vue` 删除按钮（带确认弹窗）

### Fixed

- **市场版本更新死循环（CE-4）**：`_collect_installed` 对已加载插件优先读目录 `plugin.json` 的 `version`（市场更新判定的权威来源），代码属性 `plugin.version` 仅作兜底——插件发布版本漂移（如 shiguang 代码 1.0.0 / 元数据 1.0.1）不再导致永久"可更新"

- **插件卸载后列表不更新（CE-3）**：卸载 / reload / disable / enable 成功后刷新 `pluginDetails`，并收紧合并逻辑——不再从旧缓存"复活"已卸载插件

- **build.ps1 Chromium 下载失败（CE-7）**：优先 `--only-shell`（体积小）；npmmirror 的 `chromium-headless-shell` 产物长期滞后导致 404 时自动回退完整 `chromium --no-shell`（镜像有完整 chromium），仍失败再回退官方源重试

- **EXE 启动动画风格对齐（CE-6）**：splash 纯 ctypes 配色对齐 Web UI 原神风暗色主题（背景 `#0b0f1a`、标题/强调琥珀金 `#fbbf24`、副标题天蓝 `#38bdf8`），并添加顶部/底部琥珀金强调装饰线

### Changed

- **SDK 锁定升级到 v1.13.0（shiguang-1）**：`qingci-plugin-sdk @ v1.13.0`（pyproject/build.ps1/uv.lock 同步），含 `to_v11_segment` 媒体段 `file_id`/`file`/`url` 字段回退修复——OneBot 11 发送链路不再因插件仅填 `file`/`url` 而丢失图片段

## \[1.12.0] - 2026-08-20（架构审阅阶段二 + 阶段三落地）

### Added

- **数据保留清理**：`config.log.retention_days` 配置保留天数，Bot 每日自动清理 `messages`/`sessions`/`usage_logs`/`audit_logs` 中超过保留期的记录（默认 0 不清理），防止长期运行单表无限膨胀

- **前端 API 封装层**：新增 `web/src/api/request.js`（X-API-Key 自动注入 / JSON 解析 / 401 统一跳转），`app.js` 与登录/向导视图统一接入；WS 连接抽取为 `useWebSocket` composable（token 子协议注入 + 断线重连），消息日志与对话调试视图复用

- **v11 翻译收敛 SDK**：`bot/core/v11_compat.py` 改为 `qingci_plugin_sdk.events.translate_v11_event` 薄转发（仅补 OneBot 11 平台字段），v11 <-> v12 协议映射单一来源，消除双实现漂移风险

- **插件执行阶段指标**：Matcher 指标细分为 permission / rule / handler 三阶段耗时（`avg_permission_ms` / `avg_rule_ms` / `avg_handler_ms`），插件管理面板可定位慢环节

### Changed

- **SDK 锁定升级到 v1.11.0**：`qingci-plugin-sdk @ v1.11.0`（pyproject/build.ps1/uv.lock 同步），含 `translate_v11_event` 与 `parse_cq_string` FACE 修复

- **SQLite→PG 迁移脚本加固**：日期解析 fail-fast（打印表名/行号，不再回退当前时间篡改数据）；INSERT 改 `ON CONFLICT DO NOTHING` 幂等追加，中断后 `--force` 重跑可安全跳过已迁移行

- **内核/外壳边界文档化**：ARCHITECTURE.md 记录单进程单实例约束、三外壳复用同一内核装配、`api.auth` 唯一反向依赖的边界与库化路径

## \[1.11.0] - 2026-08-20（架构审阅阶段一落地）

### Added

- **平台能力面契约化**：`PlatformAdapter` 新增 `supports_request_approval` / `supports_media_upload` / `supports_at_trigger` 能力字段与 `approve_request` 抽象方法；请求审批按能力面路由（OneBot 11 → `set_*_add_request`、OneBot 12 → `friend_request.handle` / `group_request.handle`），不再按平台名硬编码 action，新增平台无需改核心代码

- **市场归档完整性校验**：市场索引条目支持可选 `source_sha256`，HTTP 归档安装下载后校验（防传输篡改/投毒）；git 来源自带完整性跳过。Plugin-Market 的 `bump_index.py`/`validate_index.py` 同步支持该字段（64 位十六进制 + 仅限归档来源）

- **事件链路追踪**：`event_id` 经 contextvar 贯穿单条事件处理链路（分发/匹配/插件/LLM），结构化 JSON 日志自动携带 `event_id` 字段，跨模块串查"这条消息为什么没回复"

- **CI SDK 版本一致性校验**：安装后核对 `qingci_plugin_sdk.__version__` 与 `pyproject.toml` 锁定的 tag 一致（防锁错/上游漂移）

- **EXE SHA256 校验清单**：`build.ps1` 构建产物生成 `qingci-bot-ce.sha256`（exe + web index），供最终用户校验分发完整性

### Changed

- **配置** **`update()`** **深合并**：仅覆盖传入的节/字段，未提供的配置保持不变——杜绝"传部分配置静默重置其它节（如 api\_key / llm.api\_key）"的陷阱；列表整值替换、嵌套 dict 递归合并

- **热重载读写屏障**：新增 `_ReloadRWLock`——事件分发共享读、重载独占写，重载窗口内不再读到半新半旧的 Matcher 注册表/模块状态；同任务重入（handler 内触发 reload）安全跳过

### Fixed

- **HTTP 归档安装扩展名缺失修复**：下载暂存文件无扩展名时按文件头嗅探 zip/tar 格式，HTTP 归档来源安装不再报"不支持的归档格式"

- **`set_bot`** **重复注册防护**：单进程单实例约束显式化，重复注册记录告警便于排查

### Security

- **git 安装分支 SSRF 补齐**：`_fetch_plugin` 的 git 克隆前置 `is_allowed_git_url` + 私网地址校验（与归档下载同基线），`git+file://` / 内网 SSH 来源不再可绕过防护

- **SSRF 增强**：IP 字面量识别兼容十进制/十六进制/八进制混淆形式；域名连接前解析全部 A/AAAA 记录校验（缓解 DNS rebinding）；scp 风格 `git@host:path` 正确提取 host

- **tar/zip symlink 逃逸修复**：Python 3.10/3.11 手动预检拒绝 symlink/hardlink 成员（防解压越界覆写）；zip 同步拒绝符号链接条目

- **归档大小上限**：下载 200MB / 解压总量 1GB 限制（防 zip 炸弹撑爆磁盘）

- **免鉴权收紧 + CORS 收敛**：未配 api\_key 的环回豁免增加 Origin 校验（防任意网页 CSRF 驱动本地 API）；CORS 由 `*` 收敛为环回来源；WebSocket 鉴权与 HTTP 侧对齐（含 Origin 校验）

- **插件静态页面鉴权**：`/api/plugin-data/*` 静态页面向 `/api/plugin` 鉴权对齐（X-API-Key 头或 query token；未配 key 仅环回+Origin）；卸载时摘除已挂载路由

- **插件删除路径兜底校验**：`resolve() + is_relative_to` 防恶意插件名越界删除

- **依赖安装选项注入过滤**：插件 `requirements.txt` 中 `-` 开头项（pip 选项）被拒绝

- **MCP stdio 环境变量过滤**：剔除 `LD_PRELOAD` 等注入型变量；文档化高权限信任边界

- **日志密钥脱敏**：LLM 异常文本统一 `redact_secrets`（`?key=`/`Bearer`/`sk-` 等）后再落日志

- **登录限流指数退避**：连续失败冷却随次数指数增长（上限 10 分钟）

- **Docker 加固**：非 root 用户运行 + HEALTHCHECK；compose 的 OneBot 端口仅环回映射

- **基础安全响应头**：`X-Content-Type-Options` / `X-Frame-Options` / `Referrer-Policy`

- **配置脱敏后缀扩充**：`secret_key`/`access_key`/`credential`/`auth`（`aws_secret_access_key` 不再逃逸）

### Fixed

- **request Matcher 字符串回复不再静默吞掉**：字符串作为审批回复消息发送

- **审批 action 按平台路由**：OneBot 12 使用 `friend_request.handle` / `group_request.handle`

- **插件重名覆盖正常卸载旧实例**（清理调度任务/工具/页面，防幽灵资源）

- **热重载互斥锁**：`_reload_lock` 串行化并发 reload/install

- **会话阶梯惰性过期清理**：注册新阶梯时顺带回收过期驻留条目

- **RAG reload 原子替换**：临时表 + rename，建表中途失败不再丢旧索引

- **`init_db`** **迁移漂移检测**：建表后只读 `alembic check`，漂移时告警提示

- **LLM 工具收尾轮不再多余调用**：收尾轮仍返回 tool\_calls 时直接取内容/占位回复

- **实例切换先响应后退出**：`os._exit` 移入 BackgroundTask，前端可收到切换结果

- **桌面托盘退出优雅关停**：窗口关闭后请求 `/api/bot/stop` 并等待后端线程退出

- **v11 CQ 码解析**：字符串消息含 `[CQ:at,...]` 时解析为 v12 段数组（`@bot` 触发恢复）

- **SDK 依赖锁定**：`qingci-plugin-sdk @ v1.10.0`（pyproject/build.ps1/uv.lock 同步）

- **`install.sh`** **sudo 模式传递** **`WITH_GUI`**；迁移脚本时间戳解析失败告警

- **限流器定期清理**：每小时 `RateLimiter.cleanup()` 防内存缓慢增长

- **EventBus** **`subscribe_sync`** **加线程锁**；`self_id` 安全转换防状态接口 500；备份文件 chmod 0600

## \[1.10.0] - 2026-08-20（安全加固与稳定性修复）

### Added

- **EXE 内置 Playwright 浏览器（全内置 HTML 渲染）**：`build.ps1` 打包时自动下载无头 Chromium 到产物目录 `ms-playwright\`（`--only-shell`，体积更小），运行时 `main.py` 经 `PLAYWRIGHT_BROWSERS_PATH` 指向内置浏览器——EXE 开箱即可渲染签到卡等 HTML → 图片，无需最终用户另行 `playwright install chromium`。构建期支持 `PLAYWRIGHT_DOWNLOAD_HOST` 走国内镜像；下载失败时产物仍可运行，仅渲染能力降级（签到卡回退纯文本）。spec 同步 `collect_all('playwright')` 收集 Python 包，playwright 由主依赖移入可选 `[render]` 分组（`[dev]` 含 `[render]` 保证 CI 可用），`build.ps1` 补 uv 检测

### Security

- **插件归档 Zip Slip 修复**：zip 解压补成员路径预检（此前仅 tar 有防护），拒绝绝对路径（含盘符）与 `..` 穿越条目，恶意插件包不再可越出目录覆盖主机任意文件

- **SSRF 防护**：新增 `bot/plugin/ssrf.py`——市场索引 HTTP 拉取与插件归档下载禁用重定向（防 302 跳内网）、拒绝私网/环回/链路本地 IP 字面量；git 克隆 URL 增加传输协议白名单（拒绝 `ext::` 命令执行与 `file:` 协议）

- **市场安装禁止本地路径**：`PluginManager.install` 默认 `allow_local=False`，远端市场索引无法再让服务端复制任意本地目录/执行插件；本地安装需显式 `allow_local=True`

- **登录限流防伪造**：`X-Forwarded-For` 默认不再信任（可伪造换头绕过限流），需配置 `api.trust_proxy_headers=true`（部署于可信反向代理后）才启用

- **未配置 api\_key 免鉴权收紧**：留空仅本机（环回）豁免；监听暴露到局域网/公网时非本机请求拒绝访问，避免管理面无认证裸奔

### Fixed

- **LLM 会话摘要重复写 DB**：摘要压缩已把本条用户消息随 recent\_msgs 重写落库，`chat()` 跳过重复写入，模型上下文不再出现重复用户消息

- **`max_tool_rounds=1`** **时 Function Calling 失效**：工具轮次至少保留 1 轮（总轮数 = 工具轮 + 收尾轮），配置 1 也能正常调用工具

- **LLM reload 不再清空全部内存会话**：仅调参数不会重置所有用户的对话上下文（未落库轮次保留，历史无缝延续）

- **插件重载中途失败不再丢失插件**：新插件注册失败时恢复旧插件（含 matcher/页面/LLM 工具注册），避免插件从管理器静默消失

- **请求审批兼容 v11 形态**：`detail_type` 为空时回退 `request_type`，未翻译的 v11 请求事件不再静默失效；缺类型时输出告警日志

- **消息批量保存回退健壮化**：唯一冲突回退逐条保存时补全缺失字段默认值，单条缺字段不再导致整批不落库

- **`_send_reply`** **失败可感知**：三次重试后返回 False 并记录明确 error（供"必须送达"的审批等语义消息调用方判断）

- **EventBuffer 数值安全转换**：非数值 `user_id/group_id`（字符串/浮点串）不再抛 ValueError 导致事件整条丢失

- **DI 懒加载 singleton 解析**：`resolve` 经接口绑定查找时触发未初始化的 lazy singleton 工厂，不再误判"服务未注册"

## \[1.9.4] - 2026-08-19（安全与稳定性修复）

### Security

- **插件安装路径穿越修复**：市场安装强制插件名合法性校验（仅字母/数字/下划线/连字符），恶意索引 `name=".."` 不再可越出插件目录删除文件；复制改为 staging 原子替换，安装失败保留旧版本

- **删除实例路径穿越修复**：`delete_instance` 与 `DELETE /api/instances/{name}` 增加实例名合法性校验，拒绝 `..` / 隐藏目录等非法名

- **OneBot 12 加好友/加群审批修复**：审批按事件 `detail_type` 判别请求类型（此前迁移后恒为空、审批静默失效）

- **API Key 泄漏收敛**：LLM 模型列表查询 / 连接测试错误不再回显上游完整 URL（Gemini Key 随 query 入 URL）；全局异常处理器不再返回内部异常类名；HTTP 异常响应保留 `WWW-Authenticate` 头

- **配置向导跨源防护**：`/api/config/wizard` 与 `/wizard/skip` 校验浏览器 Origin 仅允许回环来源；`/wizard/skip` 增加"配置已完成则拒绝"守卫

### Fixed

- **插件子系统**：多页面插件每个页面独立挂载（`/api/plugin-data/<name>/<idx>`，`pages` 附带 `url`）；市场安装/更新双源全部失败时尽力回滚重载旧版本而非静默消失；git clone / pip 子进程 `communicate` 增加 300s 超时；同步 urllib 网络 IO 改线程池（索引拉取/归档下载不再阻塞事件循环）；tar 归档解压补成员路径预检（Zip Slip）；`discover_metadata` 修正为目录型插件扫描；`_semver_key` 兼容 `v` 前缀版本号（不再恒判可更新）；运行期动态增删 matcher 自动失效调度缓存；reload 失败写入加载错误并在插件列表展示；卸载清理 `_load_errors` 幽灵条目

- **核心运行时**：会话阶梯续接补普通异常兜底（不再中断整个事件分发）；Playwright 渲染生命周期加并发锁（防双启动/句柄互踩）；会话数超限改驱逐最旧会话（状态不再静默丢失）；`expire(ttl<=0)` 语义与 `set` 统一；OneBot 12 协议端接入触发 `notify_connected/reconnected`；OneBot 11 状态上报补 `self_id`；WS 实时消息携带 `id` 字段

- **API 层**：实例切换/改名透传 `--data-dir`/`--config`；端口分配加锁 + 显式端口冲突拒绝；删除实例失败返回真实结果；`update_command` 防 `meta=None`；`clear_all_sessions` 防 LLM 未初始化；登录限流支持反向代理 `X-Forwarded-For`；`set_plugin_config` 先校验后落盘；插件热重载 watcher 对修复后的失败插件自动重试

- **前端**：MCP 测试连接 args 类型修正、实时消息 v-for key、插件指标面板轮询不丢失、卡片 author/加载错误展示、401 全局提示、启用/禁用开关失败还原、市场刷新竞态、命令错误态、实例刷新 loading 与重复拉取、端口非法输入提示、群 ID 数字校验、向导测试连接携带鉴权头等 15 项

## \[1.9.3] - 2026-08-19（插件卸载修复）

### Fixed

- **插件卸载不再残留文件**：`DELETE /api/plugin/{name}` 由「仅卸载模块」升级为「卸载并删除插件目录」（新增 `PluginManager.remove`），修复插件市场/插件管理卸载后文件仍留在 `plugins/{name}`、市场仍显示已安装、卸载按钮反复存在的问题——删除目录后市场 `installed` 状态与按钮同步清除；内置插件仍拒绝删除，目录删除失败（文件占用）明确报错不静默残留

## \[1.9.2] - 2026-08-19（插件市场增强）

### Added

- **市场索引** **`python_requires`** **兼容声明**：市场条目可声明 Python 版本约束（PEP 440 specifier，如 `>=3.10`），市场列表每条返回 `compatible` 状态（当前 Python 是否满足）；WebUI 市场卡片对不兼容插件显示红色「不兼容当前 Python」徽标并禁用安装按钮，未声明视为兼容

- **市场索引备用源** **`market.mirror_url`**：索引拉取按 主源 → 备用源 → 磁盘缓存 → 报错 顺序回退（此前仅插件安装支持 mirror 回退）；`MarketClient.get_index` 对每个源逐次尝试并记录日志

- **插件安装** **`mirror`** **回退**：市场条目可声明主地址 `source` + 备用地址 `mirror`，安装时按 `source` → `mirror` 顺序尝试，全部失败才报错（配合索引仓库模型：插件代码留在作者仓库，市场只登记地址）。`MarketIndex` 解析新增 `mirror` 字段（缺省为空），`MarketManager.install` 增加回退逻辑

### Changed

- **文档**：最小示例插件引用改为独立仓库 [Qingci-Bot/hello](https://github.com/Qingci-Bot/hello)（README / CHANGELOG 等）

## \[1.9.1] - 2026-08-19（项目结构收敛 + 命名/组件化）

### Changed

- **项目结构重构**：`bot/core/` 收敛为纯框架层——`alerter`/`filter`/`broadcast`/`logformat`/`html_renderer` 五功能组件平铺至 `bot/` 根级；OneBot 11 适配器归入 `bot/core/platforms/onebot11.py`（`bot/core/connection.py` 保留兼容再导出）；插件协议层薄转发收拢到 `bot/plugin/protocol/` 子包（base/context/matcher/rule/permission/ratelimit/session/events），`bot/plugin/` 顶层同名文件改为兼容再导出，框架内部直接引用 protocol；`dispatcher.py` 不再 re-export `MessageContext`（改引 `protocol.context`）；打包排除 `bot.testing*`（测试沙箱不进 exe）；文档（ARCHITECTURE / PROJECT\_STRUCTURE / CODING\_STANDARDS）同步

- **命名收敛（C 类）**：登录路由 `api/routes/auth.py` → `api/routes/login.py`（消除与鉴权依赖 `api/auth.py` 的同根名混淆，`router` 更名 `login_router`）；桌面入口 `desktop/main.py` → `desktop/app.py`（消除与根入口 `main.py` 同名）；`bot/instances.py`（数据级多实例）与 `desktop/single_instance.py`（进程级单例）补充概念区分说明；`bot/i18n.py`（框架侧）与 SDK `i18n.py`（插件侧）边界说明

- **前端组件化**：新增 `web/src/components/Drawer.vue` 通用抽屉组件（Teleport + 过渡动画 + 配置/页面双抽屉复用），`PluginManager.vue` 改用它并移除内联抽屉样式；前端目录约定新增 `components/`

## \[1.9.0] - 2026-08-19（框架能力补全：HTML 渲染 + 插件 Web API）

### Added

- **插件级 Web API 注册机制（`register_api`）**：插件在 `on_load` 中经 SDK `PluginBase.register_api` 注册 HTTP 接口，框架统一挂载到 `/api/plugin-web/{plugin_name}/{path}`，鉴权对齐现有 API 体系（`X-API-Key`）——handler 契约支持 `Response` 原样返回 / `(data, status)` 二元组 / dict 自动 JSON 序列化；路由在插件加载后动态挂载（无需重启），端点按请求时动态解析插件实例与 handler（插件热重载后自动指向新实现、卸载后返回 404）；新增 `bot/plugin/webapi.py` 适配器与 10 个用例（含返回类型归一化、鉴权、卸载/热重载动态解析、幂等挂载）

- **HTML → 图片渲染服务（`bot/core/html_renderer.py`）**：基于 Playwright 无头 Chromium 将 HTML 渲染为 JPEG/PNG，供签到卡等「HTML 模板 → 图片消息」插件复用——浏览器惰性启动并复用（进程内单例）、渲染超时控制、失败自动重建浏览器；playwright 为可选依赖（`[render]` 分组），未安装/浏览器缺失时渲染能力自动降级不可用（`render_html()` 抛 `HtmlRenderUnavailableError`，调用方回退），框架启动不受影响；`GET /api/bot/status` 新增 `render` 字段暴露能力状态（`enabled`/`supported`/`available`/`reason`），插件侧经 `bot.html_renderer` 访问；新增 `render` 配置节（`enabled`/`timeout`/`format`/`quality`/`default_width`/`default_height`/`device_scale_factor`）

## \[1.8.0] - 2026-08-18（OneBot 12 迁移）

### Added

- **OneBot 12 内核**：内部事件模型全面迁移为 OneBot 12——事件以 `type` / `detail_type` 标识（`message`/`notice`/`request`/`meta`），消息以标准 `{type, data}` 段数组表达（媒体统一 `file_id` 引用），为后续跨平台开发奠定统一基础

- **SDK 消息段抽象（`segments.py`）**：新增 `SegmentType` 常量、`MessageSegment` 工厂（`text`/`mention`/`mention_all`/`image`/`voice`/`audio`/`video`/`file`/`reply`/`location`）、`Message` 容器（纯文本提取/双模嗅探），以及 v11↔v12 段双向转换（`normalize_v11_segment`/`to_v11_segment`/`segments_to_v11`/`segments_to_v12`）

- **SDK 双模事件上下文（`context.py`）**：新增 `MessageContext.from_v12_event`，以 v12 事件构造上下文并派生 v11 兼容字段；`segments` 统一存 v12 标准段，`as_v11_segments()` 提供兼容视图

- **SDK 双模类型化事件（`events.py`）**：notice/request 解析同时接受 v11（`notice_type`）与 v12（`detail_type`）事件 dict，v12 `detail_type` 自动映射回 v11 命名空间，插件侧事件类（`GroupIncreaseNotice` 等）保持不变

- **v11 事件翻译层（`bot/core/v11_compat.py`）**：纯函数将 OneBot 11 事件翻译为 OneBot 12（`message_type`→`detail_type`、`raw_message`→`alt_message`、ID 字符串化；notice 按 `notice_type`+`sub_type` 细分），无法识别类型原样返回（防御性不丢事件）

- **v11 适配器翻译接入**：`OneBotConnection`（aiocqhttp 反向 WS）收到 v11 事件先经 `v11_event_to_v12()` 归一化为 v12 再上报，核心只消费 v12 事件模型；对存量插件保留 `post_type`/`message_type`/`raw_message` 兼容字段

- **Telegram 适配器 v12 化**：`telegram.py` 归一化为 OneBot 12 事件（`mention` 段而非 `at`、`voice` 段而非 `record`），发送直接消费 v12 段数组（`image`/`voice`/`video` 段映射 `sendPhoto`/`sendVoice`/`sendVideo`）；成员变动归一化为 `group_member_increase`/`group_member_decrease`/`group_admin_set`/`group_admin_unset`

- **测试事件构造器双模**：`bot/testing/events.py` 新增 `make_v12_message_event`/`make_v12_notice_event`/`make_v12_request_event`，与 v11 构造器并存，供迁移后核心路径测试使用

- **OneBot 12 回复段判别修复**：`Message.from_raw` 对 reply 段按字段判别（`message_id`/`id`），避免 v12 reply 段被误归一化（修复方案 A 迁移中发现的关键兼容问题）

- **实例绑定主平台**：创建实例时可选择绑定主平台（`onebot` / `telegram`，`POST /api/instances` 新增 `platform` 字段，WebUI 实例创建表单新增平台下拉）——实例元数据记录 `platform`，创建时自动渲染对应适配器启用配置：OneBot 主平台启动反向 WS 服务端（`onebot.enabled: true`）、Telegram 主平台关闭反向 WS 并启用 Telegram 适配器，实现针对平台的系统设置落位

- **`onebot.enabled`** **开关**：`OneBotConfig` 新增 `enabled` 字段控制反向 WS 服务端启停（默认 `true`），`assemble_bot()` 按配置条件启动 OneBot 适配器，避免 Telegram 主平台实例空跑无用服务

- **权限/黑名单标识字符串化**：`bot.super_admin` / `bot.admin_users` / `group_blacklist` / `user_blacklist` 由数字 ID 升级为平台无关字符串（支持 QQ 号、Telegram 用户 ID 等任意平台 ID）；`before-validator` 自动将存量数字配置转为字符串，旧 config.yaml 无需手动迁移；`/blacklist` 命令、首次向导、WebUI 系统设置同步改为字符串输入

- **SDK 权限函数支持字符串 ID**：`USER` / `GROUP_MEMBER` 接受 `int` / `str` / 混合序列，内部归一化为字符串比较，与 OneBot 12 字符串 ID 语义对齐（见 Plugins-SDK 变更记录）

### Changed

- **消息发送兼容**：`send_msg`/`send_group_msg`/`send_private_msg`/`call_api` 的 `message` 参数统一接受纯文本 / v11 段数组 / v12 段数组；发往 OneBot-11 协议端时由 `segments_to_cq` 将 v12 段自动转 CQ 码（`mention`→`at`、`voice`→`record` 等）

- **平台状态按实例隔离**：`GET /api/bot/status` 的 `platforms` 列表仅上报已启用的适配器（`enabled=False` 跳过）——Telegram 主平台实例不再混入已停用的 OneBot 状态；WebUI 侧边栏平台状态按当前激活实例主平台过滤展示

- **系统设置按实例平台渲染**：WebUI 系统设置按当前实例主平台条件渲染连接配置——OneBot 实例仅显示「OneBot 连接」卡片，Telegram 实例仅显示「Telegram 连接」卡片（原同时展示两套平台配置）

- **实例管理独立页面**：侧边栏实例列表移至独立「实例管理」页面（`/instances`），侧边栏导航新增该入口；侧边栏仅保留平台连接状态指示

- **OneBot 12 原生对接（`onebot12.py`）**：新增 OneBot 12 平台适配器——aiohttp 反向 WebSocket 服务端（`platforms.onebot12.enabled/host/port/access_token` 配置，默认端口 3002），OneBot 12 实现端（NapCat / Lagrange.OneBot 等）原生接入；事件以 v12 标准格式直通 Dispatcher（无需 v11 翻译），动作以 JSON-RPC（`{action, params, echo}`）请求并通过 echo 匹配响应，`send_message` 原生消费 v12 段数组；`SUPPORTED_PLATFORMS` 新增 `onebot12` 主平台选项（创建实例可选，自动渲染对应配置），WebUI 实例管理/系统设置/仪表盘同步支持

- **实例管理页增强**：`GET /api/instances` 每实例补充 `port`/`disk_usage`（data 目录字节数）/`adapters`（config.yaml 启用的适配器摘要）；WebUI 实例表格新增端口、启用的适配器标签、数据大小列与描述小字，当前实例卡片展示端口/数据/描述元信息，创建表单新增描述与端口输入（后端 `description`/`port` 字段此前已支持但前端未暴露）

- **Telegram 特有事件补全**：`edited_message` / `callback_query` / `message_reaction` 归一化为 OneBot 12 扩展 notice 事件（`detail_type`：`message_edited` / `callback_query` / `message_reaction`），插件用 `on_notice()` 即可消费——编辑事件复用消息归一化（携带新文本 `alt_message` 与 v12 段数组，不触发消息回复避免重复响应）；按钮回调携带 `data` / `callback_query_id`（可经 `call_api("answer_callback_query")` 应答），纯 inline 按钮（无 message）不丢失数据；表情回应携带新/旧表情列表，`sub_type` 区分 add/remove/change；新增 8 个用例

- **SDK 支持** **`MessageEditedEvent`**：`parse_notice_event` 将 `detail_type=message_edited` 解析为 `MessageEditedEvent`（`message_id`/`alt_message`/`message` 段/`is_at_bot`），编辑事件在插件侧获得类型化对象（见 Plugins-SDK 变更记录）

- **修复：插件安装/拉取不再弹出 cmd 窗口**：Windows 桌面模式下 `asyncio.create_subprocess_exec` 启动 git/uv/pip 时未指定 `creationflags`，每个子进程都会弹出独立的控制台窗口；新增 `bot/plugin/_proc.py` 统一导出 `NO_WINDOW_FLAG`（`CREATE_NO_WINDOW`），插件市场索引拉取（`market.py`）、插件安装（`manager.py`）、依赖安装（`deps.py`）三处子进程调用全部传入该标志，非 Windows 平台自动退化为 0 无影响

- **前端工程质量修复**：修复 `PluginManager.vue` 的 `v-if`/`v-for` 同元素冲突与 `App.vue` 未使用变量（lint 存量 2 error 清零）；eslint 关闭与 Prettier 冲突的格式规则（`vue/html-indent` / `vue/html-self-closing` / `vue/html-closing-bracket-newline`），`web/src` 全量统一 Prettier 格式；CI 新增 `frontend` job（eslint lint + prettier check + vite build）

- **文档同步**：README / ARCHITECTURE / PLUGIN\_DEV 全面更新——产品定位改为 OneBot 12 内核 + 多平台，架构图补充 v11\_compat 翻译层与事件模型章节，插件开发指南推荐 SDK v12 消息段（v11/CQ 路径标注为平台专用）

## [1.7.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.7.0) - 2026-08-17

### Added

- **插件市场切换源 / 自定义源**：后端新增 `GET/PUT /api/plugins/market/source`——切换市场源时先持久化 `market.url`，清空旧源的内存与磁盘索引缓存（`MarketClient.clear_disk_cache()`），立即拉取新源校验，源不可用时自动回滚到原源并提示；WebUI 插件市场新增「切换源」面板，可查看当前源、输入自定义 git / HTTP 索引地址，并一键恢复官方默认（`DEFAULT_MARKET_URL`）

- **Web 关于页版本号动态化**：关于页版本号由硬编码改为从后端状态接口动态读取——`bot/__init__.py` 的 `__version__` 为唯一版本来源，`api/server.py`、`bot/core/bot.py`、`web/package.json` 与关于页统一引用，消除多处置 1.5.1/1.6.0 漂移

- **Web 关于页鸣谢清单补全**：对照 `pyproject.toml` 依赖逐项核对，补齐 `pywebview` / `pystray`（桌面端运行依赖）鸣谢

- **Telegram 增强：@提及触发与图片收发**：群聊解析 `entities`（`mention` / `text_mention`）识别 `@Bot`，命中时写入 `at` 段（`qq=self_id`）并置 `is_at_bot`，at 触发模式在 Telegram 群聊生效（私聊由 SDK 规则天然放行）；`photo` / `image/*` document 归一化为 `image` 段 + `images`（file\_id）；发送侧 `send_msg` / `call_api` 识别 `[CQ:image]` → `sendPhoto`（支持 Telegram file\_id / http(s) URL / `base64://` / `data:` / 本地路径，本地与 base64 走 multipart 上传，首图带 caption），其余不可渲染的 CQ 段降级为纯文本并合并连续空白；新增 14 个用例，`telegram.py` 覆盖升至 64%

- **Telegram 增强：成员变动通知与轮询可靠性**：`chat_member` / `my_chat_member` 成员变动归一化为 OneBot `notice` 事件（`group_increase` / `group_decrease` / `group_admin`，被邀请 `sub_type=invite`），由原有事件 Matcher 消费；轮询 offset 推进策略优化（最终采用整批确认，见下方 Changed 条目），失败更新自动确认跳过避免重放；补充 5 个用例

- **Telegram 增强：语音/视频媒体与 CQ 回复**：接收侧 `voice` → `record`、`video` / `video_note` → `video` 段；发送侧识别 `[CQ:record]` → `sendVoice`、`[CQ:video]` → `sendVideo`（与图片共用 file\_id / http(s) URL / `base64://` / 本地路径解析），`[CQ:reply,id=N]` → `reply_to_message_id` 回复指定消息；消息事件 `sub_type` 语义修正（私聊 `friend`）；新增 8 个用例

### Changed

- **Telegram 轮询改为有限并发消费**：引入 `asyncio.Semaphore`（`_MAX_CONCURRENT_UPDATES=8`）控制单批更新内的并发度，慢更新不再阻塞同批其他更新，同时避免无限并发；offset 改为整批确认（`max(update_id)+1`）后再消费，单条处理失败仅记日志且仍被确认，杜绝同一 `update_id` 失败后无限重放

- **Telegram API 调用错误分类**：新增 `TelegramAPIError` 及其子类（`TelegramUnauthorizedError`=401 / `TelegramForbiddenError`=403 / `TelegramNotFoundError`=404），`_api` 按 Telegram `error_code` 归类抛出，网络/超时等 HTTP 异常统一包装为 `TelegramAPIError`，便于上层区分 Token 失效、被禁言、目标不可达等场景

- **Telegram Bot Token 热更新**：新增 `TelegramAdapter.set_token(token)`，运行时更新 `self.token` 无需重启适配器，下次 API 调用即生效（空值拒绝并抛 `ValueError`）；适配器的随附测试新增 7 个用例

- **Telegram 轮询自适应退避与恢复探测**：连续失败按指数退避（`_BACKOFF_MIN=1.5s` 起步、封顶 `_BACKOFF_MAX=60s`），恢复后自动回到轮询间隔；判定离线（连续 ≥5 次失败触发 `notify_disconnected`）后一旦成功即广播 `notify_reconnected` 并从断连恢复，减少空闲期无效轮询开销

- **Telegram 长轮询可观测性增强**：新增 `status_info()`（合并进 `GET /api/bot/status` 的 platforms 项）暴露 `connection_state`（connected/connecting/stopped）、`consecutive_errors`、`error_count`、`last_error_time`、`last_disconnect_time`、`identity_dirty`、`backoff`；`get_status` 统一追加 `**p.status_info()`（base 默认 `{}`）

- **Telegram HTTP 超时/重试可配置化**：`TelegramAdapter` 新增 `request_timeout`（默认 `POLL_TIMEOUT+10=40s`，须大于长轮询 timeout）与 `max_retries`（默认 0，仅对 `httpx.TransportError` 网络层错误有限重试，业务错误绝无重试避免发送类重复），经 `platforms.telegram` 配置节透传入 `make_platform`

- **Telegram Token 热更新后自动重验身份**：`set_token()` 更新后置 `_identity_dirty`，轮询下一轮自动调用 `getMe` 刷新 `self_id`/`username`（新增 `refresh_identity()`，`start()` 亦复用）；重验失败仅记日志下轮再试，不中断轮询

- **版本号统一用脚本管理**：新增 `scripts/bump_version.py`——`python scripts/bump_version.py 1.7.0` 从单一输入同步升级 `pyproject.toml` / `bot/__init__.py` / `web/package.json` 三处，任一文件缺失或版本格式非法即报错；`--check` 模式可在提交前校验三处是否一致，防止漏改（用法见 `CONTRIBUTING.md`）

- **LLM 子系统测试补强（消除覆盖黑洞）**：新增 `tests/test_llm_adapter.py`（26 个用例）、`tests/test_llm_manager.py`（25 个用例）、`tests/test_llm_mcp.py`（12 个用例）——`litellm_adapter.py` 覆盖 17%→93%、`llm/manager.py` 9%→69%、`llm/mcp.py` 0%→76%（mock `_get_litellm` / 假适配器与假 DB 隔离网络）；完整套件 358 passed，整体覆盖率 45.6%→51.9%

- **行尾规范化根治 CRLF 噪音**：新增 `.gitattributes`（源码/文档统一 `eol=lf`，`*.ps1`/`*.bat` 保留 `crlf`），`git add --renormalize` 后工作树 14 个 CRLF 假 `M` 全部消失，跨平台 diff 从此干净

- **Alembic 迁移修复与 CI 冒烟**：`alembic check` 检出 `messages.message_id` 索引与模型声明漂移（迁移建表时为非唯一，模型声明 `unique=True`），新增迁移 `eebc4752a3af` 改为唯一索引（旧库若存在重复 message\_id 会在此步报错暴露）；新增 `scripts/verify_migrations.py`——隔离临时库上执行 `upgrade head` + 表完整性断言 + `alembic check`，已接入 CI quality job，防止模型改动后迁移脚本失效

- **覆盖率门槛上调**：全局 `--cov-fail-under` 40%→50%（当前 51.9%）；CI 新增 `bot/llm` 目录级门槛 70%（当前 76%），LLM 子系统覆盖率回退会被拦截

### Fixed

- **群配置「添加群」无反应**：`type=number` 输入框的 `v-model` 会把值转为数字类型，直接调用 `.trim()` 抛 `TypeError` 中断新增逻辑；改为先将输入 `String()` 转换为字符串再校验纯数字，现可正常添加群

## [1.6.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.6.0) - 2026-08-17

### Added

- **SDK git 依赖切换为 Gitee 镜像**：`pyproject.toml` 的 `qingci-plugin-sdk` git 依赖从 GitHub 主仓库切到 Gitee 镜像（`git+https://gitee.com/qingci-bot/Plugins-SDK.git@main`），国内源码安装 / Docker 构建克隆 SDK 更快更稳；本地 `build.ps1` 仍优先安装本地 SDK 源码

- **插件市场默认源改为 Gitee 镜像**：运行时拉取插件市场默认指向国内可及的 Gitee 镜像（`DEFAULT_MARKET_URL` / `MarketConfig.url` = `https://gitee.com/qingci-bot/Plugin-Market.git`），其为 GitHub 主仓库的自动同步只读镜像，国内拉取更快更稳；`market.url` 可切换至 GitHub 主仓库

- **代码托管迁移至 GitHub**：项目仓库自 AtomGit/GitCode 迁移至 GitHub 并统一文档与链接——`pyproject.toml` 的 SDK git 依赖、About 页托管信息与作者链接、README/CONTRIBUTING/CHANGELOG/ARCHITECTURE/PLUGIN\_DEV 中所有 `atomgit.com` 链接统一改为 `github.com`；Plugin-Market 的 `index.json`（homepage/source）与 raw 索引地址分支同步（`master`→`main`）

- **CI 恢复为 GitHub Actions**：项目迁移托管至 GitHub 后，CI 重新落在 `.github/workflows/ci.yml`（GitHub Actions 原生），三个 job：`quality`（ruff lint + format + mypy + pytest + 覆盖率门槛）；`docker`（`docker compose config` 校验 + 镜像构建 + 容器运行冒烟，`/api/bot/health` 30s 就绪判定）；`install-script`（`bash -n` + `SKIP_SYS_DEPS=1 ./install.sh --dev` + `main.py` 启动冒烟，60s 超时）；`docker`/`install-script` job 使用预装 Docker 的 runner 提供运行时验证，替代此前 GitCode 平台 Kaniko 无 daemon 构建的限制

- **Linux/容器部署支持**：新增 `Dockerfile`（多阶段构建，`python:3.12-slim`，Headless 后端）与 `docker-compose.yml`（端口 8080/3001 映射 + `./instances` 卷持久化），`docker compose up -d` 一键拉起；新增 `install.sh`（Linux 一键安装脚本——自动检测 Python>=3.10、优先 uv 否则 pip、可选 `--vector`/`--with-gui`/`--dev`、系统依赖 autodetect apt/dnf/apk）；`.dockerignore` 排除 venv/产物/缓存，实例目录（可能含密钥）不进镜像；README 新增「2.1 Docker 容器部署」「2.2 Linux 源码部署」指南并说明 GUI 系统依赖与单实例降级

- **Web UI 视觉一致性大修**：全站消除 115 处内联样式乱象——① 卡片间距收敛为全局 `.page-body > .card + .card` 邻接规则，删除 16 处内联 `margin-top: 22px`；② toast 通知收敛为单一系统（useToast 改模块级单例，App.vue 统一渲染顶部悬浮通知，删除 6 处页面内 toast 渲染与 5 份重复过渡动画），页内常驻提示改用新 `.status-bar` 类；③ 开关控件全局化（`.switch`/`.slider` 收敛到 main.css，删除 Settings/PluginManager scoped 重复约 80 行，GroupConfig 原生 checkbox 统一为 switch）；④ 修复悬空类——全局新增 `.btn-accent`/`.btn-warning`/`.text-muted`/`.text-secondary`/`.tag-perm` 语义修正（PluginManager 禁用按钮改警告黄、更新按钮改 primary）；⑤ 清理旧主题残留（`--primary-color`/`--text-color`/`#6f8ffc` 统一为全局变量别名，MessageLog/ChatConfig 焦点色归位 `--blue`）；⑥ grid-4 断点统一（1100px→2 列、640px→1 列，删除 Dashboard scoped 覆盖）；⑦ Dashboard 卡中卡消除、统计字号统一、启停按钮统一 btn-sm；⑧ `/setup` 首次向导路由全屏化（App.vue 豁免侧边栏）；⑨ App.vue 侧边栏/面包屑内联样式类化；⑩ tab 控件视觉统一（PluginManager 分类/主 Tab、MessageLog 下划线式）；日志容器横向滚动修复

- **WebUI 平台配置表单**：系统设置页新增「平台适配器」卡片——Telegram 启用开关（switch）、Bot Token 输入（password + 显示/隐藏，保存时 `***` 占位符自动过滤保留原值）、轮询间隔数字输入；前端 `defaultConfig` 与表单模型加入 `platforms.telegram` 节，保存时随完整配置写回；后端 `token` 后缀命中既有敏感字段遮蔽/过滤逻辑，GET/PUT 零改动

- **WebUI 平台状态展示**：`GET /api/bot/status` 新增 `platforms` 数组（各适配器名称/展示名/连接状态/心跳时间/self\_id，未启动时返回空列表）；WebUI 侧边栏状态区下方新增平台列表（状态点 + 展示名 + 在线/离线 + 心跳相对时间 tooltip）；store 新增 `platforms` 状态；TestBot `get_status` 与真实 Bot 对齐，`FakeConnection` 补全 PlatformAdapter 契约属性；测试 `test_platforms.py` 增 1 用例 + `test_api.py` 平台字段断言

- **多平台适配器**：新增 `bot/core/platforms/`（`base.py` PlatformAdapter 契约 + `telegram.py` Telegram Bot API 长轮询适配器）；事件归一化为 OneBot-11 兼容 dict（含 `platform` 字段），发送按 `MessageContext.platform` 路由到对应适配器；`OneBotConnection` 升级为实现契约的「onebot」平台（完全兼容）；配置 `platforms.telegram`（enabled/token/poll\_interval），附加平台启动失败仅记日志不阻断主平台；SDK `MessageContext` 新增 `platform` 字段（v1.6.0）；测试 `test_platforms.py` 13 用例（归一化/发送映射/API 透传/配置解析/回复路由/dispatcher 透传）

- **插件市场体验打磨**：索引条目新增 `icon`（emoji 卡片图标）/`homepage`（主页链接）/`requirements`（依赖展示）/`tags`（标签筛选）字段；新增 `GET /api/plugins/market/info` 返回市场名称/插件数/索引更新时间（墙钟）；WebUI 市场 Tab 增强——市场名 + 索引更新时间、标签筛选栏、卡片图标、依赖标签、主页链接、加载失败重试按钮、已安装插件「卸载」入口；测试 `test_market.py` 增至 10 用例

- **类型化事件的 LLM 工具化**：新增 `bot/llm/events_tools.py`——`EventBuffer` 内存环形缓冲（默认 200 条）记录 notice/request 类型化事件，Dispatcher/TestBot 分发时自动入缓冲；`register_event_tools` 幂等注册两个只读 Function Calling 工具：`get_group_events`（按群查最近入群/退群/禁言/撤回/上传等事件）与 `get_member_events`（按成员查）；事件摘要按类型化字段提取（operator\_id/duration/comment 等），结果格式化为 LLM 可读文本；仅记录仅查询，Bot 重启即清空；测试 `test_event_tools.py` 13 用例

- **插件市场（WebUI）**：新增 `bot/plugin/market.py`（MarketIndex/MarketClient/MarketManager）——集中索引（Gitee `qingci-bot/Plugin-Market`）拉取 + TTL 缓存 + 磁盘回退；列表合并已安装/可更新状态；安装/更新复用 `PluginManager.install`（卸载→覆盖重装）；WebUI 插件管理新增「插件市场」Tab（搜索/一键安装/更新/刷新）；配置 `market.url`/`market.refresh_interval`；`install()` 增强识别 `.git` 结尾 URL 为 git 仓库、`_locate_plugin_dir` 支持 `plugins/<name>/` 嵌套布局；测试 `test_market.py` 9 用例

- **类型化事件（notice/request）**：Dispatcher 在事件分发时将 notice/request 原始 dict 解析为类型化事件对象（SDK `events.py`，`bot/plugin/events.py` 转发），`MatcherContext.event` 持有，handler 按参数注解注入（如 `event: GroupIncreaseNotice`）；`resolve_handler_args` 新增事件类型注解注入规则；覆盖 9 种 notice 子类 + 2 种 request 子类，未知类型回退基类，数值安全转换，零依赖 dataclass 实现；测试 `test_typed_events.py` 10 用例

- **会话阶梯（多轮交互）**：Dispatcher 支持会话阶梯续接——handler 通过 `ctx.session`（SDK `Session`，`bot/plugin/session.py` 转发）调用 `pause()` 挂起等待同会话下一条消息续接同一 handler（跳过命令前缀规则）、`finish()` 结束、`reject()` 拒绝继续等；Session 实例跨轮复用保留自定义状态；阶梯默认 300s 超时自动失效，插件卸载/禁用时自动清理；测试 `test_session_steps.py` 7 用例覆盖 pause/reject/finish/隔离/超时/清理

- 支持基于独立插件 SDK（`qingci_plugin_sdk`）编写的外部插件：`PluginManager` 现可识别并注册 SDK 式 `PluginBase` 子类（此前仅识别 `bot.plugin.base.PluginBase`），加载时自动将 SDK 插件数据目录重定向到当前实例可写数据根（`data_root()/plugins/<name>/`），保持实例隔离

- 打包：`qingci-bot-ce.spec` 通过 `collect_all('qingci_plugin_sdk')` 将独立插件 SDK 整体打入 exe，外部插件运行时 `import qingci_plugin_sdk` 不再 `ModuleNotFoundError`；`build.ps1` 在打包前显式安装 `Plugins-SDK`（相对路径依赖在 `pyproject.toml` 中无法解析，故在构建脚本中安装源码包）

- 测试：新增 `sdk_plugin` 用例，验证 SDK 式插件可被管理器加载、`data_dir` 重定向到 bot 数据根

- 插件依赖管理：目录型外部插件加载前自动把 `requirements.txt` 声明的第三方依赖安装到实例隔离目录（`data_root()/deps/`）并注入 `sys.path`，插件可 `import` 其专属依赖且不污染主程序环境；`bot.auto_install_plugin_deps` 可关闭以满足供给链安全（默认开启）

- 打包：`qingci-bot-ce.spec` 内置 `uv`（`shutil.which('uv')` → datas，运行时 `sys._MEIPASS` 定位）并内嵌 `pip`（`collect_all('pip')`），打包模式下自动安装插件依赖到实例 `deps` 目录；源码与打包均优先 `uv pip install --target`，缺失时回退内嵌 pip

- 性能优化：`BotConfig.admin_set` 预编译集合（`super_admin` + `admin_users` 并集，O(1) 成员判断），权限判定由 O(n) 列表遍历降为 O(1)；`rule` 限流豁免与敏感词豁免同步受益

- 性能优化：`PluginManager.all_matchers(post_type)` 事件类型倒排索引，事件分发按类型直接取 Matcher，不再对全部 Matcher 线性扫描过滤

- 测试：新增 39 个用例（告警、限流、API 实例路由、登录路由、`session_scope`、RAG 增量索引等），全套件 193 个全部通过

- 引入 GitHub Actions CI（`.github/workflows/ci.yml`）：ruff lint + format + mypy + pytest + 覆盖率门槛

### Changed

- 架构：协议层（`PluginBase`/`Matcher`/`Permission`/`Rule`/`MessageContext`）统一由独立插件 SDK 维护，`bot/plugin/{base,matcher,permission,rule,ratelimit}.py` 与 `bot/core/dispatcher.py` 的 `MessageContext` 改为薄转发（`from qingci_plugin_sdk.* import *`），消除两处定义漂移（净删约 500 行重复代码）；SDK 由可选升级为主项目正式依赖（git 依赖声明于 `pyproject.toml`，构建/本地开发仍走 `build.ps1` 的 `-e` 安装）

- 架构：`QingciBot.__init__` 的组件装配（核心服务创建 + DI 注册）抽离到组合根 `bot/core/composition.py` 的 `assemble_bot()`，`__init__` 只保留配置加载与状态字段；新增 `build_bot()` 便捷入口

- 架构：全局单例 `get_bot()` 不再持有 bot 实例，改为持有 DI 容器引用、从容器解析（`resolve_sync(QingciBot)`），消除模块级 bot 状态与多实例的潜在冲突

- API：`DIContainer` 新增公开 `resolve_sync()`（同步解析，供非异步上下文）

- 弃用：`PluginBase` 旧式回调 `on_message`/`on_notice`/`on_request` 标注 deprecated，新插件请改用 Matcher（内置插件均已迁移）

- 打包：`litellm` 的 `proxy/_experimental/out`（Next.js Web 前端静态产物，约 22MB）从 datas 中过滤，exe 体积下降

- 依赖：`lancedb` 由主依赖移至 optional 的 `vector` 分组；`KnowledgeStore` 在 `lancedb` 缺失时（vector 模式）自动回退 keyword 后端并告警

- 性能优化：`bot/db` 新增 `session_scope()` 上下文管理器统一 commit/rollback/close，Database 仓储全部方法改用，减少重复样板

- 性能优化：RAG 关键词库 `add_document`/`remove_document` 改为增量索引，仅更新受影响文档，不再全量重建

- 覆盖率防回退门槛：pytest 新增 `--cov-fail-under=40`，低于 40% 直接失败

- WebSocket 鉴权：API Key 由 URL 查询参数改为子协议（`sec-websocket-protocol: api-key.<token>`）传递，避免敏感信息落入访问/代理日志；query 参数保留为兼容回退

- 前端启停 Bot 失败时通过 toast 给出明确错误提示（此前 Promise rejection 被静默吞掉）

### Fixed

- 修复 18 个既有 mypy 类型错误（内建插件 `self.bot`/`self.config`/`self.llm` 为 Optional 的 union-attr），方法入口加 `assert` 类型收缩，全量 mypy 通过

- 配置模板 `config.example.yaml` 补充 `bot.wizard_skipped` 与 `log` 节（`level`/`log_file_enabled`/`log_file_max_bytes`/`log_file_backup_count`/`log_dir`）说明

### Docs

- 全面重构文档以匹配新架构：`ARCHITECTURE.md` 新增「协议层归属」「组合根」「DI 解析单例」章节与依赖说明；`docs/PROJECT_STRUCTURE.md` 标注薄转发目录与协议层依赖方向；`docs/CODING_STANDARDS.md` 新增「协议层归属」「装配与单例」约束；`README.md` 补充 SDK 正式依赖与 `[vector]` 分组说明；`PLUGIN_DEV.md` 更新两种插件形态（基类同一来源）、示例五改为 Matcher 优先并标注旧式回调 deprecated、PEP 604 示例；`CONTRIBUTING.md` 补充 SDK 安装与协议层修改指引；插件模板同步标注旧式回调 deprecated

- `PLUGIN_DEV.md` 修正实例目录功能版本描述（「自 v1.6 起」→「自 v1.5.1 起」），补充子命令/类型化参数等示例

## [1.5.1](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.5.1) - 2026-08-16

### Added

- 实例管理：侧边栏新增实例列表，支持新建/删除/切换/重命名实例

- 实例=完全自包含目录（`instances/<name>/`，含 `config.yaml` + `plugins/` + `data/`），新增 `--instance <name>` 一次性决定 config/data\_root/plugins/port 四个维度，可整体复制/迁移/备份

- 新增实例管理 API：`GET/POST/DELETE /api/instances`、`PUT /api/instances/{name}`（重命名目录 + 更新元数据）、`POST /api/instances/{name}/start`（重启进程到目标实例）

- 运行中实例也支持重命名：改名后自动重启到新名称（复用切换实例的 relaunch 机制），避免 Windows 文件锁阻止目录改名

- `bot.paths` 新增 `plugins_dir()`/`set_plugins_dir()`：外部插件代码目录默认 `app_root()/plugins`，实例模式下指向实例内 `plugins/`

- 命令权限等级显示：`Permission` 新增 `label` 属性，内置权限标注可读标签，组合（`&`/`|`/`~`）自动生成组合标签；`describe_permission()` 返回可读标签；命令管理接口追加 `permission` 字段，Web「命令管理」表格新增权限列并映射为中文（超级管理员/管理员/所有人等）

- `on_message` 新增 `description` 参数（与 `on_command`/`on_startswith`/`on_keyword` 对齐），存入 `meta.description` 供 `/help` 与命令管理展示

### Changed

- 移除全局模式：启动必须绑定一个实例（无实例时自动创建 `default`，未指定 `--instance` 时自动启动到默认实例）

- 外部插件目录、在线安装、热重载、插件元数据发现统一改用 `plugins_dir()`，不再硬编码 `app_root()/plugins`

- 端口自动分配从 8080 起：首个实例占用 8080，后续实例依次递增

- 构建脚本 `build.ps1` 不再生成根级 `config.yaml`/`data\`：配置/插件/数据均在实例自包含目录内，产物随实例目录分发

- 优化实例管理区块样式：改用全局 CSS 变量统一配色，增强「新建/重命名/删除/切换」按钮对比度与交互（hover 高亮、当前实例琥珀高亮）

### Fixed

- 修复"切换实例/重启"实际从未生效：旧实现用 `os._exit` 终止进程，会一并杀死等待重启的后台线程，导致新进程从未被拉起。改为派发独立分离的助手进程（`desktop/relaunch.py`）等待旧进程退出后再拉起目标实例

- 修复根级 `config.yaml` 残留/兜底生成：API 鉴权与配置接口在未显式指定 `--config` 时改用 `bot.instances.default_config_path()`（默认实例的 `config.yaml`），不再回退到 `app_root()/config.yaml`，保证配置始终落在实例自包含目录内

## [1.5.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.5.0) - 2026-08-16

### Added

- 管理员细分为**超级管理员**（唯一，`bot.super_admin`）与**普通管理员**（多个，`bot.admin_users`）：`SUPERUSER` 权限仅超级可命；`ADMIN` 权限普通管理员可命，超级管理员自动继承

- 多实例支持：新增 `--data-dir` 参数指定可写数据根目录（DB/日志/插件数据等），在同一台机器上可运行多个相互隔离的实例

- 单实例保护升级：互斥名由数据根目录派生，同一实例（同数据目录）重复双击聚焦已有窗口，不同实例（不同 `--data-dir`）互不阻塞可多开

### Changed

- 内置命令权限映射：`/status`、`/clear` 降级为普通管理员（`ADMIN`）；`/blacklist`、`/filter`、`/group`、`/kb` 保持超级管理员（`SUPERUSER`）

- 限流豁免、聊天敏感词 `exempt_admins` 豁免、错误告警通知目标均同时纳入超级管理员

- 数据库、日志、备份、插件数据等所有可写路径统一改为基于 `data_root()` 解析，尊重 `--data-dir` 设置

### Fixed

- 修复双击 exe / 重复启动会新建多个界面与进程：在入口加入单实例保护（Windows 命名互斥量），重复启动时聚焦已有窗口并退出，避免多窗口与端口冲突

## [1.4.1](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.4.1) - 2026-08-14

### Fixed

- 修复内置插件（`bot/plugin/builtin/*`）从单文件迁移到目录结构后相对导入层级错误（`from ..base` → `from ...base` 等），导致内置插件在源码与打包产物中均无法加载

- `load_builtin` 增加显式内置插件清单回退：PyInstaller 打包后 `pkgutil.iter_modules` 无法扫描 PYZ 归档内模块，扫描落空时按 `_BUILTIN_PLUGINS` 清单加载（与 `qingci-bot-ce.spec` 的 hiddenimports 保持一致）

### Docs

- 同步 `ARCHITECTURE.md`、`docs/PROJECT_STRUCTURE.md` 的目录树与当前实现：修正 PyInstaller spec 文件名（`qingci-bot-ce.spec`）、`bot/core/` 补 `event_bus.py`、`bot/plugin/` 补 `ratelimit.py`/`llm_tool.py`/`watcher.py`、`builtin/` 与 `plugins/` 由单文件改为目录结构；`PLUGIN_DEV.md` 修正 spec 文件名引用

## [1.4.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.4.0) - 2026-08-14

### Added

- 参数级依赖注入：Matcher handler 参数按签名自动解析注入（`MatcherContext`、`Bot`、DI 服务），支持 `Depends(...)` 显式声明与类型注解自动注入

- 全局生命周期钩子：插件可覆写 `on_startup` / `on_shutdown` / `on_bot_connect` / `on_metaevent`，在 Bot 启动/停止、LLBot 连接建立、元事件到达时获得通知（异常隔离）

- 插件数据目录：`PluginBase.data_dir` 属性，提供插件专属数据目录 `data/plugins/<name>/`（自动创建，卸载不删除）

- 在线插件安装：`PluginManager.install(bot, source)` 支持从 git 仓库、HTTP 归档 URL、本地目录/归档安装插件到 `plugins/` 并自动安装 `requirements.txt`（或 `plugin.json` 的 `requirements` 字段）声明的依赖

- 国际化（i18n）：`I18n` 翻译器 + 插件 `i18n/<locale>.json` 翻译资源自动加载，`self.i18n` / `self._` 使用；新增 `config.yaml` 的 `lang` 字段控制全局语言（默认 `zh-CN`）

- 事件总线：`EventBus` 跨插件发布-订阅事件广播，插件无需显式依赖即可协作；支持 `subscribe`/`publish`、通配订阅 `"*"`、sync/async handler、线程安全；注入到 `PluginBase.event_bus` 与 DI 容器

- 插件级 LLM 工具声明：`@llm_tool` 装饰器让插件注册 Function Calling 工具，参与 LLM 推理；工具名自动加插件名前缀（`<plugin>_<name>`），卸载时自动注销

- 指令系统增强：`on_command` 新增 `aliases`（命令别名）、`subcommands`（子指令路由）、`args_schema`（类型化参数解析并按名注入 handler 形参）

- 配置 schema 自动生成：插件定义 `Config` 内嵌类（pydantic）自动导出 JSON Schema，Web 插件管理页据此渲染配置表单，无需手写 UI；新增 `GET/PUT /api/plugin/{name}/config` 接口

- 自动热重载：`PluginWatcher` 监听外部插件目录文件变更并自动重载插件（开发期提效）；由 `config.yaml` 的 `hot_reload.enabled` / `hot_reload.interval` 控制，默认关闭

- 细粒度事件处理钩子：新增 Matcher 运行前全局钩子（`run_preprocessor`，`bot.add_matcher_preprocessor`，在 Matcher 匹配成功后、handler 前触发，返回非 None 即拦截该 Matcher）与平台接口调用钩子（`on_calling_api`，`bot.register_api_hook` / `connection.on_api_call`，每次 OneBot API 调用前触发，可改写参数或抛异常阻止调用）

### Fixed

- 修复 `DELETE /api/log/sessions/one` 接口（`delete_session`）使用 `Request | None` 参数导致 FastAPI 启动时路由注册失败、API 无法启动的问题

### Changed

- mypy 配置 `python_version` 由 3.10 提升至 3.12，与推荐运行版本保持一致

- 代码质量维护：修复 ruff 检查 318 处、mypy 类型检查 82 处错误，并对 58 个文件统一格式化；`bot/db/database.py` 针对 SQLModel 列访问按文件禁用相关 mypy 错误码

## [1.3.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.3.0) - 2026-08-13

### Added

- 插件 Web 管理页面：`register_page(title, icon, static_dir)` 方法，插件可在 `on_load` 中注册管理页面入口；框架自动挂载插件静态文件到 `/api/plugin-data/{name}/`；前端插件管理页展示「管理」按钮，点击后右侧抽屉 iframe 加载

- 插件目录结构：`load_external_dir()` 支持目录型插件（`plugins/<name>/__init__.py`），可含 `web/` 子目录和 `plugin.json`；同名时目录型优先于文件型

- 命令管理：`Matcher.disabled` 字段支持禁用单个命令；`GET /api/command/conflicts` 列出所有命令并标记冲突；`PUT /api/command/{owner}/{command}` 支持禁用/启用/调整优先级；前端插件管理页新增「命令管理」Tab，冲突行红色高亮

### Changed

- 内置插件全部转为目录结构：`admin/`、`chat/`、`help/`、`imagegen/`、`knowledge/`

- 外部插件示例和模板转为目录结构：`hello/`、`_template/`

- 插件 API 列表接口追加 `pages` 字段

### Fixed

- 修复 `check_availability` 在 litellm 导入失败时引用未绑定局部变量导致 `NameError` 二次崩溃

- 修复中间件拦截 Matcher 时指标重复计数

## [1.2.1](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.2.1) - 2026-08-11

### Fixed

- 修复 `request` Matcher 审批结果（True/False）被丢弃，导致加好友/加群审批永不执行

- 修复 `chat()` 被取消时用户消息不回滚，导致内存与数据库残留孤立消息

- 修复连接监控回调 `awaitable` 判断使用 `asyncio.iscoroutine()` 无法识别 Future/Task，改用 `inspect.isawaitable()`

## [1.2.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.2.0) - 2026-08-10

### Added

- 插件临时禁用/启用：`enabled` 字段 + `on_disable`/`on_enable` 钩子 + API 端点 + 前端开关

- 插件状态管理：`PluginStatus` 枚举（LOADING/LOADED/DISABLED/ERROR/UNLOADING）替代原布尔值

- 插件级配置：`config.yaml` 中 `plugins.<name>` 节，插件可定义 `Config` 内嵌类自动校验

- 插件导出/导入机制：`export()` / `require()` 方法，支持插件间服务接口暴露

- 插件级中间件：`register_before()` / `register_after()` 钩子，可拦截/修改 handler 返回值

- 插件分类：`category` 字段 + 前端分类标签页筛选

- 执行指标监控：Matcher 调用次数、平均耗时、错误率 + API `/api/plugin/{name}/metrics` + 前端指标面板

- 插件元数据发现：`plugin.json` 文件 + API `/api/plugin/discover/metadata`，无需导入模块即可发现插件信息

- 帮助命令输出增强：按插件分类分组展示，支持权限过滤

- 依赖版本约束：`require` 支持 PEP 440 版本规范（如 `"chat>=1.0,<2.0"`）

- Plugins-Dev SDK 同步：新增 `PluginStatus`、`category`、`export`/`require`、中间件、`plugin_config` 等字段

- 会话状态管理：`SessionState` + `SessionStateManager`，TTL 键值存储，`ctx.session_state` 便捷访问

- 会话状态优化：`asyncio.Lock` 并发安全、`pop`/`expire`/`ttl`/`items` 便捷方法、`remove_session` 显式删除、`stats` 统计、`serialize`/`deserialize` 持久化、会话数上限保护

- 依赖注入容器：`DIContainer` 按类型自动注入，支持 SINGLETON/TRANSIENT/SCOPED 生命周期

- DI 容器优化：`asyncio.Lock` 并发安全、`register_as` 接口绑定、`Optional[X]` 类型提取、`inject` 不覆盖已赋值属性、`register_sync`/`inject_sync` 同步兼容方法

- 插件测试工具：`bot.testing` 包（TestBot 轻量测试环境 + 事件构造器），插件作者可用 pytest 模拟消息事件、断言回复与主动发送

### Fixed

- 修复 `PluginBase.require` 属性与同名方法冲突：方法改为 `get_exports()`

- 修复 `SessionStateManager.get_session` 清理时误删刚创建的会话导致 `KeyError`

- 修复 `Matcher` 不可哈希导致指标记录 `TypeError`：改为身份比较 dataclass

- 修复 `MatcherContext` 缺 `Any` 导入

- 修复首次启动向导（Setup Wizard）无鉴权可篡改配置：已配置 `api_key`/`admin_users` 后禁止重复引导

- 修复插件元数据发现接口导入路径错误导致 500

- 敏感字段脱敏增强：改为后缀匹配，覆盖 `embedding_api_key` 等字段

- 修复启动画面（splash）关闭后窗口无法销毁

- 修复 RAG 向量库同步方法阻塞事件循环：新增 `*_async` 异步方法并更新调用方

- 修复配置损坏时静默覆盖原文件：损坏文件先备份为 `.bak` 再重建默认配置

- 修复一次性（temp）Matcher 在 handler 异常后残留：移除操作移入 `finally`

- `Message.append` 支持展开列表/元组参数，非法类型抛 `TypeError`

- 修复 `LLMManager.clear_session` 内存与 DB 清除竞态：DB 清除移入会话锁内

- 修复 MCP 工具注册失败时桥接器资源泄漏：未注册 bridge 在 `finally` 中关闭

- 修复 `LLMManager.reload` 锁快照竞态：新增全局重载锁，防新建会话逃过清空

- 修复 API 删除会话绕过 LLMManager 导致内存历史"复活"：新增 `clear_session_by_key` 统一清理

- 修复会话历史查询无 id 兜底排序导致的乱序

- 修复 `GROUP_MEMBER` 权限语义：仅群聊消息生效，私聊一律不匹配

- 修复 `is_connected` 仅检测 API 通道：事件通道连接也视为已连接

- 修复对话调试 WebSocket 收到非法 `user_id` 导致连接异常断开

## [1.1.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.1.0) - 2026-08-10

### Added

- 依赖分组：`[test]` / `[build]` / `[dev]` 三级拆分，按需安装

- 代码质量工具：ruff（代码风格）、mypy（类型检查）、pre-commit hooks

- 测试用例：API 端点、配置管理、数据库操作（pytest + pytest-cov）

- 文档：CHANGELOG.md、CONTRIBUTING.md、SECURITY.md

- 前端工程化：ESLint + Prettier 配置

- 全局 API 异常处理器（统一错误响应格式）

- 日志轮转：按文件大小轮转，保留最近 N 个备份（`log.log_file_enabled` 等配置）

- 模块级 Logger（`logging.getLogger("qingci-bot.xxx")`）

### Changed

- README 大幅更新：依赖表格、测试/代码质量章节、文档链接集中管理

- 开发依赖安装命令从 `pip` 改为 `uv pip`，虚拟环境创建统一用 `uv venv`

### Fixed

- 启动窗口期事件丢失：`_running` 标志提前到 `connection.start()` 后立即设置

- `stop()` 部分清理遗漏：新增 `_started` 标志，部分启动失败时仍正常清理资源

- `LLMManager.reload()` 锁获取中断风险：用 `acquired` 列表追踪已获取锁

- `chat_with_tools()` 空指针防御：`registry` 为 None 时跳过工具执行

## [1.0.0](https://github.com/Qingci-Bot/Qingci-Bot-CE/releases/tag/v1.0.0) - 2026-08-10

### Added

- 完整的 QQ Bot 框架，对接 LLBot（OneBot 11 协议）

- 多 LLM 提供商支持：OpenAI / DeepSeek / Ollama / SiliconFlow / Claude / Gemini / 自定义

- 插件系统：借鉴 NoneBot2 的 Matcher / Rule / Permission 设计，支持热加载

- Web 管理端：Vue 3 + 原神风格暗色主题

- 桌面应用：PyWebView 套壳 + 系统托盘 + 启动加载画面

- 轻量知识库：关键词 + LanceDB 向量检索双模式

- 会话摘要：历史超长时自动压缩，保留最近 N 轮原文

- Function Calling：支持多轮工具调用（含 MCP 服务器接入）

- 定时任务调度器（基于 APScheduler）

- 错误告警：ERROR 日志达到阈值时私聊通知管理员

- 敏感词过滤

- 群粒度配置（启用/禁用 + 触发模式）

- 人格切换（/persona 命令）

- LLM 用量统计

- 审计日志

- 数据备份与恢复

- 流式对话（WebSocket + SSE）

- 完全离线运行（无 CDN 依赖）

- 一键打包为 Windows EXE（PyInstaller）

