# -*- mode: python ; coding: utf-8 -*-
# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""Qingci-Bot CE PyInstaller 打包配置（onedir 模式）

产物结构：
    dist/qingci-bot-ce/
        qingci-bot-ce.exe        # 主程序（windowed，无控制台窗口）
        _internal/               # Python 运行时与依赖
        ms-playwright/           # 内置 Playwright 无头浏览器（build.bat 下载）
        web/dist/                # Web UI（构建脚本复制，不打包进 exe）
        instances/               # 实例目录（首次启动自动创建，含 config.yaml/plugins/data）

可写资源与静态资源均按"exe 所在目录"相对路径读取（见 bot/paths.py），
因此不通过 datas 打进包内，由 build.bat 复制到产物目录分发。
自 v1.6 起配置/插件/数据已收敛到 instances/<name>/ 自包含目录，
构建产物不再生成根级 config.yaml 或 data\。

当前为 windowed（无控制台）模式（console=False），日志不可见，
建议配合 config.yaml 的文件日志使用；如需控制台可将 EXE 参数改回 console=True。
"""

import os
import shutil
import sys

from PyInstaller.utils.hooks import collect_all

# 应用图标（跨平台）：Linux / macOS 构建时该文件可能缺失，缺失则不打包 icon
# 也不传入 EXE，仅在存在时才加入 datas 与 icon 参数。
#
# macOS 单独跳过：PyInstaller 在 darwin 上要求 .icns，传 .ico 会报错；而 macOS
# 的后端是纯命令行可执行文件（不是 .app bundle，图标由 Electron 外壳的
# dmg 承担），给它挂图标没有意义。
_ICON = os.path.join('desktop', 'assets', 'app-icon.ico')
if sys.platform == 'darwin':
    _ICON = ''

# 过滤目标：litellm/proxy/_experimental/out 的前端静态产物子树
_LITELLM_OUT_PREFIX = ("litellm", "proxy", "_experimental", "out")

# litellm 携带大量数据文件（模型/provider 映射 JSON），整体收集。
# 注意：litellm.proxy 的模块被 __init__.py 顶层导入（proxy_cli），不可排除整个
# proxy；但其 proxy/_experimental/out 是 Next.js Web 前端静态产物（约 22MB），
# exe 内从不使用，故从 datas 中过滤以减小体积。
litellm_datas_all, litellm_binaries, litellm_hiddenimports = collect_all('litellm')
litellm_datas = [
    (src, dst)
    for src, dst in litellm_datas_all
    if not str(dst).split(os.sep)[:4] == list(_LITELLM_OUT_PREFIX)
]

# tiktoken 的编码数据经 tiktoken_ext 插件包加载，缺失会导致
# "Unknown encoding cl100k_base"，需整体收集并显式导入
tiktoken_datas, tiktoken_binaries, tiktoken_hiddenimports = collect_all('tiktoken_ext')

# 独立插件 SDK（qingci_plugin_sdk）：外部插件运行时 import 它，必须随主程序
# 打包；整体收集全部子模块，保证数据目录重定向等特性可用
sdk_datas, sdk_binaries, sdk_hiddenimports = collect_all('qingci_plugin_sdk')

# HTML 渲染（可选能力）：playwright Python 包随 EXE 收集，保证渲染代码可导入；
# 浏览器二进制不进 EXE（体积大），由 build.bat 下载到产物目录 ms-playwright/，
# 运行时经 PLAYWRIGHT_BROWSERS_PATH（见 main.py）定位
pw_datas, pw_binaries, pw_hiddenimports = collect_all('playwright')

# 内嵌 uv：打包模式下优先用 uv 子进程安装外部插件依赖（比 pip 更快、更干净）。
# uv 是独立二进制而非 Python 模块，用 datas 打进 _MEIPASS，运行时由
# bot/plugin/deps.py 经 sys._MEIPASS 定位并作为子进程调用；仅当构建机无 uv 时
# 才回退整包收集 pip（避免双包管理器冗余，减少数百个 vendored 文件与十余 MB 体积）。
_uv_exe = shutil.which("uv")
uv_datas = [(_uv_exe, ".")] if _uv_exe else []
if _uv_exe:
    print(f"[spec] bundling uv -> {_uv_exe} (skipping redundant pip)")
    pip_datas, pip_binaries, pip_hiddenimports = [], [], []
else:
    print("[spec] WARNING: uv not found on PATH; bundling pip as fallback")
    pip_datas, pip_binaries, pip_hiddenimports = collect_all('pip')

# 插件自带 Web 页面（静态文件）：register_page 会在运行时按「插件模块同级 web/」
# 探测目录，冻结后必须让这个目录真实存在于产物里，否则「记忆星图」入口点开是空白。
# 目录不存在时跳过（例如从裁剪过的源码树构建），不让构建失败。
_plugin_web_datas = []
for _pdir in (
    'bot/plugin/builtin/memory/web',
    'bot/plugin/builtin/knowledge/web',
    'bot/plugin/builtin/reminder/web',
):
    if os.path.isdir(_pdir):
        _plugin_web_datas.append((_pdir, _pdir))
        print(f"[spec] bundling plugin web page -> {_pdir}")

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=litellm_binaries + tiktoken_binaries + sdk_binaries + pip_binaries + pw_binaries,
    datas=litellm_datas + tiktoken_datas + sdk_datas + pip_datas + pw_datas + uv_datas
    + _plugin_web_datas
    + ([(_ICON, '.')] if os.path.exists(_ICON) else []),
    hiddenimports=[
        *litellm_hiddenimports,
        *tiktoken_hiddenimports,
        *sdk_hiddenimports,
        *pip_hiddenimports,
        *pw_hiddenimports,
        'tiktoken_ext.openai_public',
        # ---- uvicorn 运行时动态导入（五件套 + standard 附加依赖） ----
        'uvicorn.logging',
        'uvicorn.loops',
        'uvicorn.loops.auto',
        'uvicorn.protocols',
        'uvicorn.protocols.http',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan',
        'uvicorn.lifespan.on',
        'httptools',
        'watchfiles',
        'dotenv',
        'websockets',
        'websockets.legacy',
        # ---- 数据库 ----
        'aiosqlite',
        'sqlalchemy.dialects.sqlite',
        'sqlalchemy.dialects.sqlite.aiosqlite',
        # ---- Bot 依赖 ----
        'aiocqhttp',
        'apscheduler',
        'pydantic',
        'httpx',
        # ---- 内置插件（pkgutil.iter_modules 动态发现，modulegraph 不会自动收集）----
        'bot.plugin.builtin.chat',
        'bot.plugin.builtin.admin',
        'bot.plugin.builtin.help',
        'bot.plugin.builtin.imagegen',
        'bot.plugin.builtin.knowledge',
        'bot.plugin.builtin.memory',
        'bot.plugin.builtin.memory.store',
        'bot.plugin.builtin.memory.extract',
        'bot.plugin.builtin.reminder',
        'bot.plugin.builtin.reminder.store',
        'bot.plugin.builtin.reminder.parser',
        'bot.plugin.builtin.voice',
        # ---- 新功能模块（延迟导入，modulegraph 不会自动收集）----
        'bot.core.message',          # 类型化消息构造器（Message/MessageSegment）
        'bot.core.platforms.feishu', # 飞书 / Lark 适配器（make_platform 内延迟导入）
        'bot.llm.mcp',               # MCP 桥接（setup_mcp_tools 内延迟导入）
        'mcp',
        'mcp.client.stdio',
        'mcp.client.streamable_http',
        # ---- 向量知识库（VectorKnowledgeStore 内延迟导入）----
        'lancedb',
        'pyarrow',
        'bot.rag.extractors',
        'pypdf',
        # ---- desktop 导出（Python 侧桌面辅助：跨进程重启助手 / 单实例互斥） ----
        'desktop.py.relaunch',
        'desktop.py.single_instance',
        # ---- 以模块名形式被导入的入口脚本 ----
        'main',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 排除运行时依赖树里不存在的大包，防止开发机上误装后被 PyInstaller 收进产物
        'tkinter',
        'matplotlib',
        'notebook',
        'pytest',
        'IPython',
        'jupyter',
        'nbconvert',
        'scipy',
        'sklearn',
        'torch',
        'tensorflow',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

# Linux 下开启 strip 剥离 .so 扩展（pyarrow/lancedb/cryptography 等）调试符号以减小包体；
# Windows 默认无 strip 工具，macOS 剥离可能破坏已签名的 Mach-O，故仅 Linux 开启。
_STRIP = sys.platform.startswith('linux')

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='qingci-bot-ce',
    debug=False,
    bootloader_ignore_signals=False,
    strip=_STRIP,
    upx=False,
    console=False,       # console=True 便于查看日志；改 False 可去掉控制台窗口
    icon=_ICON if os.path.exists(_ICON) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=_STRIP,
    upx=False,
    name='qingci-bot-ce',
)