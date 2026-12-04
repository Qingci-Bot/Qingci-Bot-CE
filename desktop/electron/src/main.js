// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

"use strict";

/**
 * Qingci-Bot CE Electron 主进程
 *
 * 架构：Electron 作为桌面壳，spawn 一个 Python 后端进程（main.py --backend），
 * 窗口加载后端 HTTP 提供的 Web UI（http://127.0.0.1:<port>/ui）。前端通过
 * 同源相对路径 /api、/api/ws 访问后端，CORS/WebSocket 环回鉴权天然放行。
 *
 * 职责：
 *  - 实例解析：先以 --resolve-instance 探测实例元数据（data_dir/port/host）
 *  - 单实例：基于 data-dir 退化的控制端口实现 per-data-dir 单实例（同目录聚焦、
 *    不同 data-dir 可并行多开）
 *  - 生命周期：spawn Python 后端、解析 READY 信号、退出时回收子进程
 *  - 桌面能力：系统托盘、关闭驻留后台、真正的退出流程
 */

const { app, BrowserWindow, Tray, Menu, nativeImage, ipcMain, session } = require("electron");
const { spawn, spawnSync } = require("child_process");
const { Worker } = require("worker_threads");
const net = require("net");
const path = require("path");
const fs = require("fs");
const os = require("os");
const crypto = require("crypto");
const { startRenderServer } = require("./render_server");

const RS = "\u001E"; // Record Separator，与 main.py --backend 的 READY 信号分隔符一致

// ── 目录名统一 ───────────────────────────────────────────────
// Electron 默认拿 package.json 的 name（qingci-bot-ce-desktop）当 userData 目录名，
// 与产品名不一致，用户会在 AppData 下看到两个目录。这里统一成产品名。
// 必须在任何 userData 访问之前设置。
const PRODUCT_DIR_NAME = "Qingci-Bot CE";
// 旧版本（≤1.18.11）用的 userData 目录名，仅用于迁移与清理
const LEGACY_USER_DATA_NAME = "qingci-bot-ce-desktop";

function appDataRoot() {
  return app.getPath("appData");
}

function legacyUserDataDir() {
  return path.join(appDataRoot(), LEGACY_USER_DATA_NAME);
}

try {
  app.setPath("userData", path.join(appDataRoot(), PRODUCT_DIR_NAME));
} catch (e) {
  // 极端情况下设置失败就沿用默认目录，不影响启动
}

// ── Linux 任务栏/Dock 图标关联 ──────────────────────────────
// 安装包的 .desktop 项（qingci-bot-ce.desktop，StartupWMClass=qingci-bot-ce）
// 需要窗口的 WM_CLASS（X11）/ app_id（Wayland）与之匹配，GNOME/Dock 才能把
// 窗口关联到已安装应用并显示产品图标。Electron 默认用 package.json 的 name
// （qingci-bot-ce-desktop）作这两者，与 .desktop 不一致 → 托盘有图标、
// Dock 上却是通用图标。显式指定为安装包 executableName，两个显示服务器各自生效。
if (process.platform === "linux") {
  app.commandLine.appendSwitch("class", "qingci-bot-ce");
  app.commandLine.appendSwitch("wayland-app-id", "qingci-bot-ce");
}

// ── 主进程日志（落盘到后端 data 目录 logs/electron.log，排障用） ──
let _logStream = null;
let _logRoot = null;
function _logInit(root) {
  if (!root || _logRoot === root) return;
  _logRoot = root;
  try {
    const dir = path.join(root, "logs");
    fs.mkdirSync(dir, { recursive: true });
    _logStream = fs.createWriteStream(path.join(dir, "electron.log"), { flags: "a", encoding: "utf8" });
  } catch (e) { /* 日志不可用不阻塞主流程 */ }
}
function elog(...parts) {
  const line = `[${new Date().toISOString()}] ${parts.map(p => (typeof p === "string" ? p : String(p && p.message || p))).join(" ")}`;
  if (_logStream) { try { _logStream.write(line + "\n"); } catch (_e) {} }
  if (isDev()) console.log(line);
}
function logHintPath() {
  const root = _logRoot || (instanceMeta && instanceMeta.data_dir) || app.getPath("userData");
  return path.join(root, "logs", "electron.log");
}

// ── 配置与路径 ────────────────────────────────────────────────
// 打包目录：desktop/electron/ 下；Python 产物由 build 脚本放置到 app 相邻的 backend/ 目录。
// 开发目录：desktop/electron/ 的上级两级为项目根（含 main.py / .venv）。
const APP_ROOT = path.resolve(__dirname, "..", "..");

function isDev() {
  return !app.isPackaged;
}

// PyInstaller 产物名跨平台：Windows 为 qingci-bot-ce.exe，Linux/macOS 无扩展名
const BACKEND_EXE = process.platform === "win32" ? "qingci-bot-ce.exe" : "qingci-bot-ce";

function resolvePython() {
  if (isDev()) {
    // venv 布局跨平台不同：Windows 为 Scripts/python.exe，POSIX 为 bin/python。
    // 只找 Scripts 会让 Linux 开发时回落到 PATH 里的 python3（可能缺依赖）。
    const venvCandidates = [
      path.join(APP_ROOT, ".venv", "Scripts", "python.exe"),
      path.join(APP_ROOT, ".venv", "bin", "python"),
    ];
    const found = venvCandidates.find((p) => fs.existsSync(p));
    return {
      cmd: found || (process.platform === "win32" ? "python" : "python3"),
      script: path.join(APP_ROOT, "main.py"),
    };
  }
  // 打包：后端以**单个 zip** 随包分发（resources/backend.zip），首次启动由
  // prepareBackend() 解压到 userData 下再启动。这样安装阶段只写 1 个大文件，
  // 避免 NSIS 逐个落盘数千个文件 + 杀毒软件逐个扫描导致的安装缓慢。
  if (!backendRoot) {
    throw new Error("后端尚未解压（prepareBackend 未执行）");
  }
  return { cmd: path.join(backendRoot, BACKEND_EXE), script: null };
}

/**
 * 在 worker_threads 工作线程中解压 backend.zip（并在非 Windows 上单次遍历还原 Unix 权限位），
 * 避免阻塞 Electron 主线程与启动页渲染，同时避免重复把几百 MB 归档读入内存两次。
 */
function extractBackendInWorker(zipPath, dir) {
  return new Promise((resolve, reject) => {
    const worker = new Worker(path.join(__dirname, "extract_worker.js"), {
      workerData: { zipPath, dir, isWin: process.platform === "win32" },
    });
    let settled = false;
    worker.once("message", (msg) => {
      settled = true;
      resolve(msg || { ok: true, restored: 0 });
    });
    worker.once("error", (err) => {
      if (!settled) {
        settled = true;
        reject(err);
      }
    });
    worker.once("exit", (code) => {
      if (!settled && code !== 0) {
        settled = true;
        reject(new Error(`解压工作线程异常退出（code=${code}）`));
      }
    });
  });
}

/**
 * 兜底修正解压后后端产物的可执行权限与 macOS quarantine 属性。
 *
 * Unix 权限位已在 extract_worker.js 解压阶段按 zip 清单逐项还原；
 * 若清单未携带权限（restored === 0），此处兜底补主程序 0755。
 */
function finalizeBackendPermissions(dir, restored) {
  if (process.platform === "win32") return;
  const forceMode = (p, mode) => {
    try {
      fs.chmodSync(p, mode);
      return true;
    } catch (e) {
      elog("[electron] chmod 失败:", p, String(e && e.message || e));
      return false;
    }
  };

  if (restored > 0) {
    elog(`[electron] 已按清单还原 ${restored} 个可执行文件的权限位`);
  } else {
    // 兜底：清单无权限信息时，至少保证能启动
    elog("[electron] zip 未携带权限位，回退为主程序补 0755");
    forceMode(path.join(dir, BACKEND_EXE), 0o755);
  }
  // 无论哪条路径，最后都确保主程序可执行（幂等）
  forceMode(path.join(dir, BACKEND_EXE), 0o755);

  // macOS：清掉解压出来的文件上的 quarantine 属性。
  //
  // 应用从 dmg 装进 /Applications 后，系统会给 .app 内所有文件打上
  // com.apple.quarantine（来源隔离标记）。backend.zip 解压出的后端子进程
  // 会继承该标记，首次被 spawn 时可能被 Gatekeeper 拦下（表现为后端起不来、
  // 界面一直停在启动页）。而用户已经为这个应用点过「打开」，再让子进程单独
  // 被拦一次没有意义。
  //
  // 失败不影响启动：xattr 不可用或没有该属性时只记日志，交给系统默认行为。
  if (process.platform === "darwin") {
    try {
      spawnSync("xattr", ["-dr", "com.apple.quarantine", dir], { timeout: 15000 });
      elog("[electron] 已清理解压目录的 quarantine 属性");
    } catch (e) {
      elog("[electron] 清理 quarantine 属性失败（忽略）:", String((e && e.message) || e));
    }
  }
}

/**
 * 首次启动时把 resources/backend.zip 异步解压到 dataHome/backend/<version>/。
 *
 * 已解压过（存在 .ready 标记且可执行文件在）则直接复用；否则在工作线程中解压并清理旧版本目录。
 */
async function prepareBackend() {
  const version = app.getVersion();
  // 解压到数据目录下：这是几百 MB 的产物，应和实例数据放在一起，
  // 而不是散落在 userData 里（userData 只留 Electron 自己的缓存）。
  const base = path.join(dataHome || app.getPath("userData"), "backend");
  const dir = path.join(base, version);
  const marker = path.join(dir, ".ready");

  if (fs.existsSync(marker) && fs.existsSync(path.join(dir, BACKEND_EXE))) {
    backendRoot = dir;
    return dir;
  }

  const zipPath = path.join(process.resourcesPath, "backend.zip");
  if (!fs.existsSync(zipPath)) {
    throw new Error(`后端归档缺失：${zipPath}`);
  }

  elog("[electron] 首次启动，异步解压后端到", dir);
  const { restored = 0 } = await extractBackendInWorker(zipPath, dir);
  finalizeBackendPermissions(dir, restored);
  fs.writeFileSync(marker, version);
  backendRoot = dir;

  // 升级后旧版本的解压目录不再需要，异步后台清理（失败不影响启动）
  fs.promises.readdir(base).then((entries) => {
    for (const name of entries) {
      if (name === version) continue;
      fs.promises.rm(path.join(base, name), { recursive: true, force: true }).catch((e) => {
        elog("[electron] 清理旧后端目录失败（忽略）:", String(e));
      });
    }
  }).catch((e) => {
    elog("[electron] 扫描旧后端目录失败（忽略）:", String(e));
  });
  return dir;
}

// command-line args 传递给后端（排除 electron 自身 args 与由壳注入的 --backend）
function forwardArgs() {
  const start = process.defaultApp ? 2 : 1;
  const argv = process.argv.slice(start).filter((a) => a !== "--desktop" && a !== "--backend");
  return argv;
}

// 取 launch args 中 `--flag value`（空格分隔）的取值；`--instance=val` 形式不属于
// 后端 _build_start_args 派发约定，此处不处理。未找到返回 null。
function argValue(argv, flag) {
  const i = argv.indexOf(flag);
  return i !== -1 && i + 1 < argv.length ? argv[i + 1] : null;
}

/**
 * 截断 stdout 缓冲中已完整消费的 "QINGCI_*" 信号前缀（RS...RS 包裹）。
 * 保留未闭合的尾部（可能是被 chunk 切半的信号），避免每次 data 反复重扫已消费信号。
 */
function trimConsumed(buf) {
  let idx = 0;
  let lastEnd = 0;
  while (true) {
    idx = buf.indexOf(RS + "QINGCI_", idx);
    if (idx === -1) break;
    const end = buf.indexOf(RS, idx + 2);
    if (end === -1) break; // 信号未完整，保留等待续尾
    lastEnd = end + 1;
    idx = end + 1;
  }
  return lastEnd > 0 ? buf.slice(lastEnd) : buf;
}

/**
 * 解析实例元数据：运行 `python main.py --resolve-instance <args>` 并解析第一行 JSON。
 * 复用与真实启动完全一致的实例推导逻辑，得到 data_dir/port/host。
 */
function resolveInstance() {
  const { cmd, script } = resolvePython();
  const args = [];
  if (script) args.push(script);
  args.push("--resolve-instance", ...forwardArgs());
  let res;
  try {
    res = spawnSync(cmd, args, { encoding: "utf8", timeout: 20000, env: backendEnv() });
  } catch (e) {
    throw new Error(`后端实例解析进程启动失败: ${e.message}`);
  }
  if (res.status !== 0) {
    throw new Error(`实例解析失败(status=${res.status}): ${(res.stderr || "").slice(0, 800)}`);
  }
  const line = (res.stdout || "").split(/\r?\n/).find((l) => l.trim().startsWith("{"));
  if (!line) throw new Error("实例解析未返回 JSON 元数据");
  return JSON.parse(line);
}

// ── per-data-dir 单实例（控制端口） ─────────────────────────
// data-dir -> 稳定控制端口，作为同目录实例的唯一标识：
//  - 本进程能成功监听该端口 => 首个实例，继续
//  - 端口被占用 => 已有同目录实例，向其发出 "focus" 后退出
function controlPortFor(dataDir) {
  const hash = crypto.createHash("sha256").update(dataDir.toLowerCase()).digest();
  return 55000 + (hash.readUInt16BE(0) % 2000); // 55000~56999
}

function acquireSingleInstance() {
  const meta = resolveInstance();
  const port = controlPortFor(meta.data_dir);
  return new Promise((resolve, reject) => {
    const server = net.createServer((sock) => {
      sock.on("data", (d) => {
        if (d.toString().trim() === "focus") {
          showOrCreateMainWindow({ focus: true });
        }
      });
    });
    server.once("error", (err) => {
      if (err.code === "EADDRINUSE") {
        // 已有同名实例：通知其聚焦并放弃本进程
        const c = net.connect({ port, host: "127.0.0.1" });
        c.on("connect", () => {
          c.write("focus");
          setTimeout(() => c.end(), 100);
        });
        c.on("error", () => {});
        resolve({ isPrimary: false, meta });
      } else {
        reject(err);
      }
    });
    server.listen(port, "127.0.0.1", () => {
      resolve({ isPrimary: true, meta, server });
    });
  });
}

// ── 全局状态 ─────────────────────────────────────────────────
let mainWindow = null;
let tray = null;
let backend = null; // spawned Python 子进程
let backendRoot = null; // 打包形态下后端解压目录（prepareBackend 设置）
let dataHome = null; // 实例数据根（安装时选定；独立于安装目录，卸载不删）
let controlServer = null;
let renderServer = null; // 本地 HTML 渲染桥接服务（复用 Electron 内置 Chromium）
let isQuitting = false;
let instanceMeta = null;
let currentBackendPort = null; // 当前就绪后端端口（供窗口销毁后从托盘重建加载）
let pendingRelaunchArgs = null; // 后端请求切实例时的目标启动参数（QINGCI_RELAUNCH 信号）
let readyTimer = null;          // 后端就绪超时定时器
let abnormalExitCount = 0;      // 连续异常退出计数（防抖）
let lastAbnormalExit = 0;       // 上一次异常退出时间戳

// RELAUNCH 信号参数白名单：仅允许派生自后端 _build_start_args 的转发标志
const RELAUNCH_ALLOWED = new Set(["--instance", "--data-dir", "--host", "--port", "--config", "--rename-dir", "--no-bot"]);

function clearReadyTimer() {
  if (readyTimer) { clearTimeout(readyTimer); readyTimer = null; }
}

// 校验/清洗 RELAUNCH 目标参数：含非白名单标志时整体拒绝，避免异常内容触发异常重启
function sanitizeRelaunchArgs(arr) {
  if (!Array.isArray(arr)) return null;
  const out = [];
  for (const t of arr) {
    if (typeof t !== "string") return null;
    if (t.startsWith("--") && !RELAUNCH_ALLOWED.has(t)) return null;
    out.push(t);
  }
  return out;
}

/**
 * 后端进程环境变量。打包形态下注入 QINGCI_APP_DIR 指向桌面 EXE 所在目录，
 * 让后端（bot/paths.py 的 instances_dir）把实例/数据落在桌面 EXE 旁的
 * instances/ 下，而非后端 onedir 所在的 resources/backend/。源码/onedir 直跑
 * 不注入该变量，实例随 app_root()/instances 自包含分发。
 *
 * Linux（deb / rpm）：程序装在 /opt/<pkg>/，属安装包管理范围，升级会整体替换，
 * 绝不能让数据写进去。此时只注入 QINGCI_DATA_HOME（解析到 XDG 数据目录），
 * 不注入 QINGCI_APP_DIR —— 后端据此把数据根定在用户数据目录。
 */
function backendEnv() {
  const env = Object.assign({}, process.env);
  if (!isDev()) {
    // 数据根独立于安装目录：升级/卸载都不会删
    if (dataHome) {
      env.QINGCI_DATA_HOME = dataHome;
      if (process.platform !== "win32") {
        // Linux 不需要（也不应）把数据落到程序目录，显式不设置 QINGCI_APP_DIR
        delete env.QINGCI_APP_DIR;
      }
    } else {
      env.QINGCI_APP_DIR = path.dirname(app.getPath("exe"));
    }
  }
  if (renderServer) {
    env.QINGCI_HTML_RENDER_URL = renderServer.url;
    env.QINGCI_HTML_RENDER_TOKEN = renderServer.token;
  }
  return env;
}

// 图标解析：electron-builder 把 build/ 当作 buildResources，不会打进 asar，
// 所以打包后 __dirname/../build/icon.png 并不存在（窗口与托盘会退化成系统默认图标）。
// 图标改由 extraResources 复制到 resources/icon.png，这里按运行环境择一。
function resolveIconPath() {
  const packaged = path.join(process.resourcesPath, "icon.png");
  if (fs.existsSync(packaged)) return packaged;
  return path.join(__dirname, "..", "build", "icon.png");
}

/**
 * 锁定窗口宽高比（等比例缩放）
 *
 * 三层兜底，因为各平台能力不同：
 * 1) `setAspectRatio` —— macOS / Windows 原生支持，拖动时由系统约束，最平滑
 * 2) `will-resize` —— Windows / macOS 的拖动事件，系统未约束时（如从边缘单边拖）
 *    用 preventDefault + setSize 自行纠正；Linux 不触发该事件
 * 3) `resize` 去抖 —— Linux 没有前两者，只能在用户松手后按目标比例纠正一次；
 *    拖动过程中会短暂变形，但不会留下错误比例
 *
 * 只锁定用户拖动缩放；程序自身的 setSize（如最大化/全屏）不干预。
 */
function lockAspect(win, ratio) {
  const TOLERANCE = 0.012; // 允许 1.2% 误差，避免像素取整导致来回抖动

  const fixByHeight = () => {
    const [w, h] = win.getSize();
    if (!w || !h) return;
    if (Math.abs(w / h - ratio) <= TOLERANCE) return;
    win.setSize(Math.max(1, Math.round(h * ratio)), h);
  };
  const fixByWidth = () => {
    const [w, h] = win.getSize();
    if (!w || !h) return;
    if (Math.abs(w / h - ratio) <= TOLERANCE) return;
    win.setSize(w, Math.max(1, Math.round(w / ratio)));
  };

  // 1) 系统级约束（不支持的平台会静默忽略或抛错）
  try {
    win.setAspectRatio(ratio, { width: 0, height: 0 });
  } catch {
    /* 平台不支持，交给下面两层 */
  }

  // 2) 拖动中约束：高度变化为主（用户多从下边框拖），宽度变化为主时按宽度纠正
  win.on("will-resize", (event, newBounds) => {
    if (win.isMaximized() || win.isFullScreen()) return;
    const { width, height } = newBounds;
    if (!width || !height) return;
    if (Math.abs(width / height - ratio) <= TOLERANCE) return;
    event.preventDefault();
    // 取变化更大的一边作为主导，另一维按比例推导
    const [curW, curH] = win.getSize();
    const widthChanged = Math.abs(width - curW) >= Math.abs(height - curH);
    const fixedW = widthChanged ? width : Math.round(height * ratio);
    const fixedH = widthChanged ? Math.round(width / ratio) : height;
    win.setSize(Math.max(1, fixedW), Math.max(1, fixedH));
  });

  // 3) Linux 兜底：松手后纠正（150ms 去抖，避免拖动过程中的 resize 风暴）
  let timer = null;
  win.on("resize", () => {
    if (win.isMaximized() || win.isFullScreen()) return;
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      if (win.isDestroyed()) return;
      fixByHeight();
    }, 150);
  });

  // 最大化/全屏时不要强行改回，退出后再纠一次
  win.on("unmaximize", () => setTimeout(fixByHeight, 60));
  win.on("leave-full-screen", () => setTimeout(fixByWidth, 60));
}

function makeWindow({ error = false } = {}) {
  // 宽高比固定为初始尺寸之比：等比例缩放，避免布局被拉伸变形
  const width = error ? 640 : 1100;
  const height = error ? 420 : 750;
  const win = new BrowserWindow({
    width,
    height,
    minWidth: error ? 480 : 800,
    minHeight: error ? 300 : 600,
    title: "Qingci-Bot CE",
    autoHideMenuBar: true,
    icon: resolveIconPath(),
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, "preload.js"),
    },
  });
  // 点击关闭 = 销毁窗口以释放渲染进程内存，仅保留轻量主进程与托盘
  // （真正退出走托盘「退出」；若尚未建托盘如启动失败页，则关窗直接退出避免无头残留）
  win.on("close", () => {
    if (!isQuitting && !tray) {
      isQuitting = true;
      app.quit();
    }
  });
  win.on("closed", () => {
    if (mainWindow === win) mainWindow = null;
  });

  lockAspect(win, width / height);
  return win;
}

// 产品目录名固定为安装器使用的名称。
// 产品目录名与安装器保持一致（常量定义在文件顶部）

/**
 * 安装器写入选择结果的位置，按可靠性排序：
 * 1) EXE 同目录 —— 与正在运行的程序必定同处一地，不受用户配置文件差异影响
 * 2) %APPDATA%\<产品目录> —— 安装目录被清理后仍可参考
 */
function dataDirRecordPaths() {
  return [
    path.join(path.dirname(app.getPath("exe")), "datadir.txt"),
    path.join(app.getPath("appData"), PRODUCT_DIR_NAME, "datadir.txt"),
  ];
}

/** 未选择时的默认数据目录（与安装器默认值保持一致） */
function defaultDataHome() {
  if (process.platform !== "win32") {
    // Linux（deb / rpm 安装版）：数据属于「用户数据」而非配置，按 XDG 规范放
    // $XDG_DATA_HOME（默认 ~/.local/share）下。不能沿用 appData（= ~/.config）：
    // 该目录用于配置，把数百 MB 的后端与实例数据放进去不符合发行版惯例，
    // 也容易被「清理配置目录」的操作误删。
    // 更不能放在 app.getPath("exe") 旁：那是 /opt/<pkg>/，包升级会整体替换。
    const xdgData = process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share");
    return path.join(xdgData, PRODUCT_DIR_NAME);
  }
  const localAppData = process.env.LOCALAPPDATA || app.getPath("appData");
  return path.join(localAppData, PRODUCT_DIR_NAME, "data");
}

/**
 * 解析实例数据根目录。
 *
 * 顺序：安装器写入的 datadir.txt > 默认 %LOCALAPPDATA%\Qingci-Bot CE\data。
 * 该目录独立于安装目录——NSIS 升级/卸载只清理 $INSTDIR，不会碰这里。
 */
function resolveDataHome() {
  for (const record of dataDirRecordPaths()) {
    try {
      if (!fs.existsSync(record)) continue;
      const v = fs.readFileSync(record, "utf8").trim();
      if (v) {
        elog("[electron] 数据目录来自", record, "->", v);
        return v;
      }
    } catch (e) {
      elog("[electron] 读取失败（跳过）:", record, String(e));
    }
  }
  elog("[electron] 未找到数据目录记录，使用默认值");
  return defaultDataHome();
}

/**
 * 兜底恢复：安装器升级前会把旧 instances 暂存到 %TEMP%\qingci-bot-ce-instances。
 * 正常流程安装结束时会还原；若还原失败或安装被中断，暂存会留下——这里搬到数据根。
 */
function recoverStashIfNeeded(home) {
  try {
    const stash = path.join(os.tmpdir(), "qingci-bot-ce-instances", "instances");
    if (!fs.existsSync(stash)) return;

    const target = path.join(home, "instances");
    if (fs.existsSync(target) && fs.readdirSync(target).length > 0) return;

    elog("[electron] 检测到未还原的数据暂存，恢复到", target);
    fs.mkdirSync(home, { recursive: true });
    fs.cpSync(stash, target, { recursive: true, force: true });
    elog("[electron] 数据恢复完成（暂存保留在", stash, "）");
  } catch (e) {
    elog("[electron] 数据暂存恢复失败（忽略）:", String(e));
  }
}

/**
 * 把旧版本留在安装目录旁的 instances/ 迁到数据根。
 *
 * 只读不删：同卷用 rename（瞬时），跨卷退回复制并**保留原目录**作为备份。
 * 目标已有内容时不动，避免覆盖新数据。
 */
function migrateLegacyInstances(home) {
  try {
    const target = path.join(home, "instances");
    if (fs.existsSync(target) && fs.readdirSync(target).length > 0) return;

    // 候选来源（按新旧顺序）：
    // 1) 旧版本放在 EXE 旁的 instances/
    // 2) 1.18.7 早期版本误用 app.getPath("userData") 导致数据落在
    //    %APPDATA%\qingci-bot-ce-desktop\data\instances
    const candidates = [
      path.join(path.dirname(app.getPath("exe")), "instances"),
      path.join(legacyUserDataDir(), "data", "instances"),
    ];

    for (const legacy of candidates) {
      if (!fs.existsSync(legacy)) continue;
      if (fs.readdirSync(legacy).length === 0) continue;

      elog("[electron] 发现旧数据目录，迁移到", target, "来源:", legacy);
      fs.mkdirSync(home, { recursive: true });
      try {
        fs.renameSync(legacy, target);
        elog("[electron] 已迁移（rename）");
      } catch (e) {
        elog("[electron] 无法直接移动，改为复制（保留原目录）:", String(e));
        fs.cpSync(legacy, target, { recursive: true, force: true });
      }
      return;
    }
  } catch (e) {
    elog("[electron] 旧实例目录迁移失败（忽略）:", String(e));
  }
}

/**
 * 清理旧版 userData 里可重建的产物。
 *
 * ≤1.18.11 把后端解压到 %APPDATA%\qingci-bot-ce-desktopackend（约 700MB）。
 * 现在解压到数据目录，旧目录纯属占空间——只删 backend/，其余不动：
 * 实例数据已由 migrateLegacyInstances 迁走，Electron 缓存无害，避免误删用户数据。
 */
function cleanupLegacyUserData() {
  try {
    const legacyBackend = path.join(legacyUserDataDir(), "backend");
    if (!fs.existsSync(legacyBackend)) return;
    fs.rmSync(legacyBackend, { recursive: true, force: true });
    elog("[electron] 已清理旧版解压目录:", legacyBackend);
  } catch (e) {
    elog("[electron] 清理旧解压目录失败（忽略）:", String(e));
  }
}

function showBootWindow() {
  const win = makeWindow();
  mainWindow = win;
  win.loadFile(path.join(__dirname, "..", "build", "boot.html"));
  win.show();
  return win;
}

function loadAppURL(win, port) {
  currentBackendPort = port;
  win.loadURL(`http://${instanceMeta.host}:${port}/ui`);
  win.show();
}

/**
 * 显示主窗口；若此前关闭窗口退到托盘已销毁渲染进程，则按当前后端状态重建窗口。
 */
function showOrCreateMainWindow({ focus = true } = {}) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    if (focus) mainWindow.focus();
    return mainWindow;
  }
  let win;
  if (currentBackendPort && instanceMeta) {
    win = makeWindow();
    mainWindow = win;
    loadAppURL(win, currentBackendPort);
  } else {
    win = showBootWindow();
  }
  if (focus) win.focus();
  return win;
}

function launchError(msg) {
  elog("[electron] 启动失败:", String(msg));
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(`
      <body style="background:#0b0f1a;color:#e5e7eb;font-family:sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;margin:0">
        <h2 style="color:#fbbf24">启动失败</h2>
        <p style="white-space:pre-wrap;max-width:540px;color:#9ca3af">${String(msg)}</p>
        <button id="q" style="margin-top:20px;padding:8px 24px;background:#38bdf8;border:none;color:#0b0f1a;border-radius:6px;cursor:pointer">退出</button>
        <script>
          document.getElementById('q').addEventListener('click', () => { window.qingci && window.qingci.quit(); });
        </script>
      </body>`)}`);
    mainWindow.show();
  } else {
    const win = makeWindow({ error: true });
    mainWindow = win;
    win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(`
      <body style="background:#0b0f1a;color:#e5e7eb;font-family:sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;margin:0">
        <h2 style="color:#fbbf24">启动失败</h2>
        <p style="white-space:pre-wrap;max-width:540px;color:#9ca3af">${String(msg)}</p>
        <button id="q" style="margin-top:20px;padding:8px 24px;background:#38bdf8;border:none;color:#0b0f1a;border-radius:6px;cursor:pointer">退出</button>
        <script>
          document.getElementById('q').addEventListener('click', () => { window.qingci && window.qingci.quit(); });
        </script>
      </body>`)}`);
    win.show();
  }
}

function showTray() {
  const iconPath = resolveIconPath();
  const icon = fs.existsSync(iconPath) ? nativeImage.createFromPath(iconPath) : nativeImage.createEmpty();
  tray = new Tray(icon);
  tray.setToolTip("Qingci-Bot CE");
  const menu = Menu.buildFromTemplate([
    { label: "显示窗口", click: () => { showOrCreateMainWindow({ focus: true }); } },
    { type: "separator" },
    {
      label: "退出",
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(menu);
  tray.on("click", () => { showOrCreateMainWindow({ focus: true }); });
}

/**
 * spawn Python 后端进程，等待 READY 信号。
 * relaunchArgs：切实例/改名重启时为后端指定目标启动参数（--instance etc.，
 * 由后端 QINGCI_RELAUNCH 信号交回）；否则沿用 Electron 启动时的原始参数。
 */
function startBackend(relaunchArgs = null) {
  const { cmd, script } = resolvePython();
  const args = [];
  // 开发模式始终带脚本路径（relaunch 亦然）；打包模式 script 为 null，直接走 exe
  if (script) {
    args.push(script);
  }
  args.push("--backend");
  args.push(...(relaunchArgs && relaunchArgs.length ? relaunchArgs : forwardArgs()));

  backend = spawn(cmd, args, {
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
    env: backendEnv(),
  });
  elog("[electron] spawn 后端:", cmd, args.join(" "));

  // B2：就绪超时保护，避免无限卡在启动画面
  clearReadyTimer();
  readyTimer = setTimeout(() => {
    clearReadyTimer();
    elog("[electron] 后端就绪超时（90s），终止该进程");
    if (backend && !backend.killed) { try { backend.kill(); } catch (_e) {} }
    launchError(`后端启动超时（90 秒）未就绪，进程已终止。\n日志：${logHintPath()}`);
  }, 90000);

  let stdoutBuf = "";
  backend.stdout.on("data", (chunk) => {
    stdoutBuf += chunk.toString();
    // QINGCI_READY <port>：后端就绪，供 UI 加载
    const rIdx = stdoutBuf.indexOf(RS + "QINGCI_READY ");
    if (rIdx !== -1) {
      const val = stdoutBuf.substring(rIdx + 2); // 跳过起始 RS
      const end = val.indexOf(RS);
      const tok = (end === -1 ? val : val.substring(0, end)).trim();
      const port = parseInt(tok.split(/\s+/)[1], 10);
      if (port) {
        instanceMeta.port = port;
        clearReadyTimer();
        abnormalExitCount = 0;
        elog("[electron] 后端就绪，port:", port);
        onBackendReady(port);
      }
    }
    // QINGCI_RELAUNCH <json>：后端请求切实例，记录目标参数待退出后重新拉起
    const lIdx = stdoutBuf.indexOf(RS + "QINGCI_RELAUNCH ");
    if (lIdx !== -1) {
      const val = stdoutBuf.substring(lIdx + 2); // 跳过起始 RS
      const end = val.indexOf(RS);
      const tok = (end === -1 ? val : val.substring(0, end)).trim();
      const j = tok.indexOf(" ");
      const jsonStr = j === -1 ? "" : tok.substring(j + 1);
      if (jsonStr) {
        try {
          const parsed = JSON.parse(jsonStr);
          const cleaned = sanitizeRelaunchArgs(parsed);
          if (cleaned && cleaned.length) {
            pendingRelaunchArgs = cleaned;
            abnormalExitCount = 0;
            elog("[electron] 收到 RELAUNCH 请求:", jsonStr);
          } else {
            pendingRelaunchArgs = null;
            elog("[electron] RELAUNCH 参数不在白名单或为空，已忽略:", jsonStr);
          }
        } catch (e) {
          pendingRelaunchArgs = null;
          console.error("[electron] RELAUNCH 参数解析失败:", e);
          elog("[electron] RELAUNCH 参数解析失败:", String(e && e.message || e));
        }
      }
    }
    // 截断已消费的 QINGCI_* 信号，避免每个 chunk 反复重扫
    stdoutBuf = trimConsumed(stdoutBuf);
  });
  // 后端 stderr 一并采集到 electron 日志（后端自身文件日志之外的最小诊断兜底）
  backend.stderr.on("data", (chunk) => {
    const s = chunk.toString().trim();
    if (s) { elog("[backend] ", s); }
  });
  backend.on("error", (err) => {
    clearReadyTimer();
    elog("[electron] 后端进程启动失败:", String(err && err.message || err));
    console.error("[electron] 后端进程启动失败:", err.message);
    launchError(`后端进程启动失败：${err.message}\n日志：${logHintPath()}`);
  });
  backend.on("exit", (code) => {
    clearReadyTimer();
    if (isQuitting) return;
    if (pendingRelaunchArgs) {
      const target = pendingRelaunchArgs;
      pendingRelaunchArgs = null;
      elog("[electron] 按 RELAUNCH 切实例");
      handleRelaunch(target);
      return;
    }
    if (code !== 0) {
      // B3：连续异常退出计数，达阈值即停止（提示排查，避免反复拉起-崩溃）
      const now = Date.now();
      if (now - lastAbnormalExit > 5000) abnormalExitCount = 0;
      lastAbnormalExit = now;
      abnormalExitCount++;
      elog(`[electron] 后端异常退出 (${code})，连续第 ${abnormalExitCount} 次`);
      if (abnormalExitCount >= 3) {
        launchError(`后端进程连续退出（${abnormalExitCount} 次），已停止自动重启。\n请检查日志：${logHintPath()}`);
        return;
      }
      launchError(`后端进程异常退出 (${code})\n日志：${logHintPath()}`);
    }
  });
}

/**
 * 切实例/改名：后端退出后由 Electron 直接拉起新进程，壳不退出。
 * 支持 --rename-dir from to：在旧进程退出（文件锁释放）后改名，再启动新实例。
 * 实例根目录从当前 data_dir 推导（<根>/<name>/data），开发与打包（resources/backend）
 * 两种布局统一正确。
 */
function handleRelaunch(args) {
  abnormalExitCount = 0;
  clearReadyTimer();
  // 实例根目录 = data_dir 上溯两级；打包时 data_dir 位于 resources/backend/instances/<n>/data
  const base = (instanceMeta && instanceMeta.data_dir)
    ? path.resolve(instanceMeta.data_dir, "..", "..")
    : path.join(APP_ROOT, "instances");

  const renameIdx = args.indexOf("--rename-dir");
  if (renameIdx !== -1 && renameIdx + 2 < args.length) {
    const from = args[renameIdx + 1];
    const to = args[renameIdx + 2];
    args.splice(renameIdx, 3);
    const fromDir = path.join(base, from);
    const toDir = path.join(base, to);
    try {
      if (fs.existsSync(fromDir) && !fs.existsSync(toDir)) {
        fs.renameSync(fromDir, toDir);
      }
    } catch (e) {
      console.error("[electron] 实例改名失败（不阻塞启动）:", e);
    }
  }

  // 刷新 instanceMeta 指向目标实例，使随后的 loadAppURL / 后续切换读到新元数据；
  // 无显式 --data-dir（常见：仅透传 --instance）时按实例根目录推导目标 data。
  const inst = argValue(args, "--instance") || (instanceMeta && instanceMeta.instance) || null;
  if (instanceMeta && inst) {
    const dd = argValue(args, "--data-dir");
    instanceMeta.instance = inst;
    instanceMeta.data_dir = dd ? path.resolve(dd) : path.join(base, inst, "data");
  }

  // 新后端就绪后刷新窗口到新实例端口
  currentBackendPort = null;
  const prevHandler = onBackendReadyHandler;
  onBackendReadyHandler = (port) => {
    instanceMeta.port = port;
    const win = mainWindow && !mainWindow.isDestroyed() ? mainWindow : showBootWindow();
    loadAppURL(win, port);
    onBackendReadyHandler = prevHandler;
  };
  startBackend(args);
}

let onBackendReadyHandler = null;
function onBackendReady(port) {
  if (onBackendReadyHandler) onBackendReadyHandler(port);
}

// 启动失败页的「退出」按钮
ipcMain.on("quit", () => {
  isQuitting = true;
  app.quit();
});

app.whenReady().then(async () => {
  // 清 HTTP 缓存：桌面壳升级后，Chromium 磁盘缓存里可能仍是上一版 Web UI 的
  // index.html 与 bundle（启发式缓存会命中而不 revalidate），URL 又与解压目录
  // 无关，导致「升级了但界面还是旧行为」（1.22.3-rc3 实测：缓存的 rc2 页面保存
  // payload 不含 platforms.qq，表现为 QQ 凭据填了保存却一直不生效）。后端已对
  // HTML 发 no-cache（见 api/server.py 的 _WebUIStaticFiles），这里每次启动再
  // 清一次双保险；仅清 HTTP 缓存，不动 Cookie / localStorage 等持久化数据。
  try {
    await session.defaultSession.clearCache();
    elog("[electron] HTTP 缓存已清理");
  } catch (e) {
    elog("[electron] 清理 HTTP 缓存失败（忽略）:", String(e));
  }

  // 实例数据放在「安装时选定的数据目录」（默认 %APPDATA%\<app>\data），
  // 独立于安装目录——NSIS 升级/卸载只清理 $INSTDIR，不会碰到数据。
  // 旧版本把数据放在 EXE 旁的 instances/，由 migrateLegacyInstances 迁走。
  try {
    // 打包形态：首次启动要解压后端（数千个文件，十几秒）。先出启动页并让出
    // 一帧，避免解压期间白屏；解压完成后才做实例探测（探测本身要调后端）。
    if (!isDev()) {
      showBootWindow();
      await new Promise((r) => setTimeout(r, 120));
      dataHome = resolveDataHome();
      // 明确创建出来：安装时选了目录但从未创建，用户会以为选择没生效。
      // 创建失败（盘符不存在 / 无权限）时回退默认目录，并大声记日志——
      // 静默失败会让用户以为选择无效。
      try {
        fs.mkdirSync(path.join(dataHome, "instances"), { recursive: true });
      } catch (e) {
        elog("[electron] ERROR 无法创建数据目录，回退默认:", dataHome, String(e));
        dataHome = defaultDataHome();
        fs.mkdirSync(path.join(dataHome, "instances"), { recursive: true });
      }
      elog("[electron] 数据目录:", dataHome);
      recoverStashIfNeeded(dataHome); // 先救暂存，再迁移旧位置
      migrateLegacyInstances(dataHome);
      cleanupLegacyUserData();
      await prepareBackend();
    }

    const { isPrimary, meta, server } = await acquireSingleInstance();
    instanceMeta = meta;
    _logInit(instanceMeta.data_dir);
    elog("[electron] 壳启动，instance:", instanceMeta.instance || "", "data-dir:", instanceMeta.data_dir, "host:", instanceMeta.host);
    if (!isPrimary) {
      // 同目录已有实例，已通知聚焦，本进程退出
      app.quit();
      return;
    }
    controlServer = server;

    // 打包形态的启动页已在解压前创建，避免重复建窗
    if (isDev()) showBootWindow();
    showTray();
    // 启动本地 HTML 渲染桥接服务（复用 Electron 内置 Chromium，避免桌面包再捆绑 Playwright 浏览器）
    try {
      renderServer = await startRenderServer();
      elog("[electron] 本地 HTML 渲染服务就绪:", renderServer.url);
    } catch (e) {
      elog("[electron] 启动本地 HTML 渲染服务失败（将回退后端 Playwright）:", String((e && e.message) || e));
    }
    startBackend();

    // 后端就绪后加载真实 UI（复用启动窗口）
    onBackendReadyHandler = (port) => {
      const win = mainWindow && !mainWindow.isDestroyed() ? mainWindow : showBootWindow();
      loadAppURL(win, port);
    };
  } catch (err) {
    elog("[electron] 启动流程异常:", String(err && err.message || err));
    launchError(String(err && err.message ? err.message : err));
  }
});

// 后台完全退出时回收后端进程
app.on("before-quit", () => {
  isQuitting = true;
});
app.on("will-quit", () => {
  if (backend && !backend.killed) {
    try {
      backend.kill();
    } catch (e) { /* ignore */ }
  }
  if (controlServer) {
    try { controlServer.close(); } catch (e) { /* ignore */ }
  }
  if (renderServer) {
    try { renderServer.close(); } catch (e) { /* ignore */ }
  }
  if (tray) tray.destroy();
});
app.on("window-all-closed", () => {
  // 关闭即驻留托盘，不退出（除非 isQuitting）。不调用 app.quit() 即可驻留。
  if (isQuitting) app.quit();
});
app.on("activate", () => {
  showOrCreateMainWindow({ focus: true });
});