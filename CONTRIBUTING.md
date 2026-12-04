# Contributing to Qingci-Bot-CE

感谢你对 Qingci-Bot-CE 的关注！欢迎任何形式的贡献。

## 行为准则

请保持友善和尊重，遵循专业沟通标准。

## 如何贡献

### 报告 Bug

1. 在 [Issues](https://github.com/Qingci-Bot/Qingci-Bot-CE/issues) 中搜索是否已有相同问题
2. 如果没有，创建新 Issue，包含：
   - 清晰的问题描述
   - 复现步骤
   - 期望行为 vs 实际行为
   - 环境信息（Python 版本、操作系统、配置等）
   - 相关日志截图

### 功能建议

1. 在 Issues 中先讨论，确认功能方向
2. 描述清楚使用场景和期望效果

### 提交代码

1. Fork 本仓库
2. 创建功能分支：`git checkout -b feat/your-feature`
3. 遵循代码规范：
   - Python: 遵循 `ruff` 规则（配置见 `pyproject.toml`）
   - 前端: 遵循 ESLint + Prettier 规则
   - 提交信息: 使用 [Conventional Commits](https://www.conventionalcommits.org/) 格式
   - **异常处理**：降级路径允许 `except Exception`，但必须留痕（debug 日志或明确回退分支），
     禁止裸 `except: pass`。完整约定见 `docs/CODING_STANDARDS.md` 第 2 节
4. 确保测试通过：`pytest`
5. 提交 Pull Request

   > **CI 路径分级**：PR 会全量上报必需检查，但 Docker 构建 / Python 3.11 兼容矩阵 /
   > 依赖审计 / install.sh 冒烟（ci.yml），以及前端（ci-web.yml）、桌面壳（ci-desktop.yml）
   > 检查按**变更路径**条件执行——未命中路径时对应检查输出 Skipped（分支保护计为通过）。
   > 纯文档 PR 不会触发无关全量构建。

### 版本号管理

升级版本号时**不要手动逐文件修改**，使用统一脚本一次同步全部版本字段：
`pyproject.toml`（打包/CI 读取）、`bot/__init__.py`（`__version__`，后端 `/api/bot/status` 及 Web 关于页据此动态显示）、`web/package.json` 与 `web/package-lock.json`（含 `packages` 两处）、`desktop/electron/package.json` 与 `desktop/electron/package-lock.json`（含 `packages` 两处，安装包版本号来源）。

```bash
python scripts/bump_version.py 1.23.0     # 示例：换成目标版本号，从单一输入同步升级全部版本字段
python scripts/bump_version.py --check    # 提交前自查各处是否一致（防止漏改）
```

任一文件缺失版本字段、版本格式非法时脚本会明确报错，绝不静默漏改。升级版本后请同步更新 `CHANGELOG.md`（Keep a Changelog 风格）。

> **`uv.lock` 生成约束**：若本机配置了 pip 镜像（`pip.conf` / `~/.config/uv/uv.toml`），
> 直接 `uv lock` 会把镜像地址写进锁文件，CI（官方源）随即判定锁文件过期而失败。
> 请始终用 `uv lock --default-index https://pypi.org/simple` 生成；CI 有一道检查会拦截
> 含非官方索引的锁文件（含 SDK 在内，所有包都只允许 `pypi.org/simple`）。
>
> 注意 `uv run` / `uv sync` 也会隐式重解析：当本机默认索引与锁文件里记录的来源不一致时，
> 它们会按本机镜像重写锁文件的 `source` 与 wheel URL（版本与 hash 不变，只是 URL 全被换掉，
> 表现为上千行 diff）。**每次 `uv run` 后提交前请 `git checkout -- uv.lock`**，
> 只有确实要改依赖时才用上面的 `--default-index` 重新生成。

### Dependabot 的 Python 依赖 PR 需要接管

Dependabot 的 pip 生态更新**只改 `pyproject.toml` 的版本区间，从不更新 `uv.lock`**，
而 CI 用 `uv sync --locked`，所以这类 PR 会在第一步直接失败：

```
error: The lockfile at `uv.lock` needs to be updated, but `--locked` was provided.
```

接管方式（已脚本化，默认预览、`--yes` 才推送）：

```bash
scripts/relock_dependabot_pr.sh <PR号>          # 切分支、并入 main、重新锁、跑 ruff，只看 diff
scripts/relock_dependabot_pr.sh <PR号> --yes    # 确认后提交并推送
```

脚本做的事：校验作者与状态 → 切到 PR 分支 → 并入 `origin/main` → `uv lock --default-index https://pypi.org/simple`
→ `uv lock --check` → 若碰了 ruff 钉子则用新版本跑 `check` / `format --check` →（`--yes`）提交推送。

> 为什么不做成 GitHub Action 自动修：`GITHUB_TOKEN` 的推送**不会触发新的 workflow run**
> （防止递归），而 dependabot 触发的 `pull_request` 默认还可能只拿到只读 token。
> 要让自动修复后 CI 自动重跑，需要一个 PAT 或 GitHub App token 存为 secret——
> 在补齐该 secret 之前，本地脚本是可靠的那一半。

### 预发布（rc）与正式发布

版本号里带 `rc` 就是预发布，不带就是正式发布——**由 tag 决定，不需要改 workflow**：

```bash
python scripts/bump_version.py 1.23.0-rc1   # 各文件版本同步为 1.23.0-rc1
git tag -a v1.23.0-rc1 -m "v1.23.0-rc1"
git push origin v1.23.0-rc1                  # → GitHub Release 标记为 Pre-release
```

- `rc` 版本：GitHub Release 标记 **Pre-release**，且**不替换 Latest**（正式版下载入口仍指向稳定版）
- 正式版本：正常 Release，自动成为 Latest
- 打包侧有两种写法，**分工不同，不要混**：
  - **包元数据**（deb `Version` / rpm `Version` 字段）必须是 `~`：`1.23.0-rc1` → `1.23.0~rc1`。
    因为 `dpkg --compare-versions 1.23.0~rc1 lt 1.23.0` 为真，而 `1.23.0-rc1` 反而**大于**
    `1.23.0`（连字符是 revision 分隔符）——用连字符会让 rc 排到正式版之后，升级方向就反了。
    electron-builder 对桌面包内建该转换，`scripts/pack_linux_server.sh` 对服务端包用同一规则。
  - **文件名**保持 `-`（原始版本号），六件产物统一为 `…-1.23.0-rc1-…`。原因是 GitHub 会把
    release asset 名里的 `~` 换成 `.`，若文件名带 `~`，同一批产物就会出现 `-rc1`（桌面）
    与 `.rc1`（服务端）两种写法。文件名不参与版本比较，无需带 `~`
- rc 的 CHANGELOG 段落照常写在 `[1.23.0-rc1]` 下；正式发布时再补 `[1.23.0]`

## 开发环境

### 后端

```bash
# 克隆仓库
git clone https://github.com/Qingci-Bot/Qingci-Bot-CE.git
cd Qingci-Bot-CE

# 创建虚拟环境
uv venv
.venv\Scripts\activate  # Windows
source .venv/bin/activate  # Linux/macOS

# 安装开发依赖（含插件协议层 SDK，从官方 PyPI 安装）
# 推荐用 uv sync：严格按 uv.lock 安装，与 CI 解析结果完全一致
uv sync --locked --extra dev

# 本地开发 Plugins-SDK 时，用 -e 安装覆盖 PyPI 版本（与 build.bat 一致）
uv pip install -e ..\Plugins-SDK

# 运行测试
uv run pytest

# 代码检查
uv run ruff check .
uv run ruff format --check .

# 类型检查
uv run mypy api bot desktop plugins
```

> **协议层说明**：`bot/plugin/protocol/{base,context,matcher,permission,rule,ratelimit,session,events}.py` 为 `qingci_plugin_sdk` 薄转发（`bot/plugin/` 顶层同名模块为兼容再导出）。修改权限语义、匹配规则、基类等协议行为时，请前往 [Plugins-SDK](https://github.com/Qingci-Bot/Plugins-SDK) 仓库修改、发版到官方 PyPI，再在主项目更新 `pyproject.toml` 里的 SDK 版本区间（与 `bot/plugin/abi.py` 的 `SDK_ABI_RANGE` 同步，契约测试锁两边一致）并重新 `uv lock`（CI 会校验安装版本落在区间内 + ABI 符号清单齐全）；主项目内只改运行时逻辑（如 `bot/plugin/manager.py`、`bot/plugin/llm_tool.py`）。

### 前端

```bash
cd web
npm install
npm run dev       # 开发服务器
npm test          # 单元测试（vitest，覆盖请求层/store/composable）
npm run lint      # 代码检查
npm run format    # 代码格式化
```

### 构建 EXE / deb / rpm / Docker

桌面分发为两步打包：先出 Python 后端 onedir，再用 electron-builder 出桌面壳 EXE（Windows 安装版 + 绿色解压 zip）或 deb / rpm（Linux）。Linux 另有 headless 服务端包（含 systemd 单元），由 `scripts/pack_linux_server.sh` 直接打包同一份 onedir。

```bash
# 第一步：Python 后端 onedir（含 Web UI 构建、SDK -e 安装、Playwright 浏览器下载）
uv pip install -e ".[build]"
.\build.bat       # Windows
./build-unix.sh  # Linux（等价脚本；构建前先 uv sync，SDK 随依赖装好）

# 第二步：Electron 桌面壳（需 Node.js 22+/npm；Electron 45.4.x，与 CI 的 Node 22 一致；内嵌上一步产出的后端）
.\build-electron.bat                          # Windows：qingci-bot-ce-<ver>-x64-setup.exe + -portable.zip
cd desktop/electron && npm run build:linux     # Linux deb + rpm（需系统具备 rpm 与 fakeroot）

# 可选：headless 服务端包（deb / rpm，含 systemd 单元，无需 Electron）
bash scripts/pack_linux_server.sh --version <版本号>
```

**发布流水线（推荐，自动）**：打 `vX.Y.Z` tag 即自动构建并上传分发包到同名 Release、推 Docker 镜像到 `ghcr.io`，无需手动上传/构建，见 [`.github/workflows/release.yml`](.github/workflows/release.yml)。流水线会校验产物命名与包元数据一致（`dpkg-deb -f` / `rpm -qp`），并在两个构建 job 都成功后由 `checksums` job 从资产 digest 生成 `SHA256SUMS.txt`——**不要手工上传产物**，否则校验和会与 Release 内容不一致。命名规则见 [docs/PACKAGING.md](./docs/operations/packaging.md#产物命名与校验)；带 `rc` 的 tag 自动发预发布，见下文「预发布（rc）与正式发布」。

> 构建详见 [docs/PACKAGING.md](./docs/operations/packaging.md)「打包与发布」与 `build.bat` / `build-unix.sh` / `build-electron.bat` / `scripts/pack_linux_server.sh`。onedir（`dist\qingci-bot-ce\`）只含后端不含桌面壳；桌面壳由 electron-builder 承担，Windows 安装版/绿色解压版与 Linux deb/rpm 均内嵌后端。**Linux 不提供 AppImage**。**实例数据不在安装目录内**：Windows 安装版由向导选定数据目录（默认 `%LOCALAPPDATA%\Qingci-Bot CE\data`），Linux 桌面版按 XDG 落在 `~/.local/share/Qingci-Bot CE`，服务端包固定在 `/var/lib/qingci-bot-ce-server`（均可用 `QINGCI_DATA_HOME` 覆盖），升级与卸载不会触碰数据。直接执行 `pyinstaller qingci-bot-ce.spec` 也能出 onedir 后端，但缺少 Web UI 产物复制与浏览器下载步骤。

## 项目结构

```
Qingci-Bot-CE/
├── main.py           # 后端入口
├── api/              # FastAPI 接口层
│   ├── server.py     # 应用装配与路由挂载
│   ├── auth.py       # 鉴权 / 审计横切逻辑
│   └── routes/       # REST 路由（auth/bot/config/group/log/plugin/...）
├── bot/              # Bot 核心逻辑
│   ├── core/         # 生命周期、连接、调度、分发、DI、组合根装配、事件总线、会话状态
│   │   ├── composition.py  # 组合根（assemble_bot 组件装配）
│   │   └── bot.py          # Bot 主类（get_bot 经 DI 解析）
│   ├── plugin/       # 插件系统（协议层薄转发 SDK，含 builtin/ 内置插件）
│   ├── llm/          # LLM 管理、适配器、工具调用（Function Calling / MCP）
│   ├── db/           # 数据库 ORM、仓储与迁移
│   ├── rag/          # 知识库检索（lancedb 可选依赖）
│   ├── testing/      # TestBot 测试沙箱
│   ├── config.py     # 配置管理
│   ├── i18n.py       # 国际化翻译器
│   ├── instances.py  # 实例管理（instances/<name>/ 自包含目录）
│   └── paths.py      # 路径解析（app_root / data_root / plugins_dir）
├── web/              # Vue 3 前端（src/ 下 views/stores/router/composables/styles）
├── desktop/          # 桌面应用（窗口、托盘、启动页、single_instance 单实例保护、relaunch 跨进程重启）
├── instances/        # 实例注册表（运行时生成；每个实例一个自包含目录，无全局模式）
├── plugins/          # 外部插件目录（_template 为插件模板，hello 为示例）
├── migrations/       # Alembic 数据库迁移
├── tests/            # pytest 测试（plugin_pkg/ 为测试插件）
├── scripts/          # 工具脚本（如 bump_version 版本升级、SQLite→PostgreSQL 迁移）
└── docs/             # SETUP / CONFIGURATION（使用与配置）+ 规范文档（结构 / 编码约定）
```

### 产物归属约定

本仓库是 `Qingci-Bot` 根目录下的子项目之一。**所有运行产物（缓存、构建产物、egg-info 等）必须产生在本目录内**，不得写入外层根目录，避免污染其他子项目。缓存目录已在 `.gitignore` 中忽略，无需提交。

## 插件开发

请参考 [Plugins-SDK](https://github.com/Qingci-Bot/Plugins-SDK) 独立开发仓库。

## 许可证

本项目采用 [GPL-3.0-or-later](LICENSE) 许可证，并依 GPLv3 第 7 条附加了「保留声明 / 修改版须改名 / 不得暗示背书」三项条款（完整文本见 [NOTICE](NOTICE)，说明见 [README 许可证章节](README.md#许可证)）。提交代码即表示你同意在此许可证及附加条款下发布你的贡献。

**新增源码文件必须带版权声明**：每个 `.py` / `.js` / `.vue` / `.css` / `.spec` 文件开头都要有 Copyright 行与 `SPDX-License-Identifier`（CE 另有一行指向 NOTICE 的 §7 附加条款）。统一用脚本处理，不要手写以免格式漂移：

```bash
python scripts/license_headers.py --fix     # 补齐缺失声明（幂等，保留 shebang / 编码行 / 换行风格）
python scripts/license_headers.py --check   # 检查；CI 由 tests/test_license_headers.py 调用，漏写即失败
```

**版权归属**：本仓库与 Plugins-SDK 原为个人项目、后转入 Qingci-Bot 组织维护，版权完整归
Zhou Zhe (aka luoqingci) 个人所有，组织**不是共同版权人**（组织持有的是永久、不可撤销的
GPLv3 许可与维权授权，见 NOTICE）。因此源码头的版权行只有个人姓名；贡献者保留
其各自贡献的版权，提交贡献即表示同意按 GPLv3 及 NOTICE 中的附加条款发布。