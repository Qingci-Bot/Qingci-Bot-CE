// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

"use strict";

/**
 * 桌面端本地 HTML → 图片渲染桥接服务（复用 Electron 内置 Chromium）。
 *
 * 设计要点：
 * - 仅监听 127.0.0.1 随机临时端口，并要求每次启动随机生成的 Bearer Token，
 *   防止本机其他进程未授权调用。
 * - 使用隐藏的 offscreen BrowserWindow 渲染后立即销毁窗口，渲染完毕不常驻额外内存。
 * - 通过临时 .html 文件加载，避免 data: URL 长度限制（支持内嵌字体/base64 图片）。
 * - 供 Python 后端 bot/html_renderer.py 在桌面模式下直接调用，使桌面包无需捆绑
 *   第二份 Playwright Chromium（节省约 400+ MB 未压缩体积）。
 */

const { BrowserWindow } = require("electron");
const http = require("http");
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");

const MAX_BODY_BYTES = 8 * 1024 * 1024; // 8 MB HTML 上限
const ANIMATION_DISABLE_STYLE =
  "<style>* { animation: none !important; transition: none !important; }</style>";

function constantTimeEquals(a, b) {
  const bufA = Buffer.from(String(a || ""), "utf8");
  const bufB = Buffer.from(String(b || ""), "utf8");
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
}

function readJsonBody(req, maxBytes) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    req.on("data", (chunk) => {
      total += chunk.length;
      if (total > maxBytes) {
        req.destroy();
        reject(Object.assign(new Error("请求体过大"), { statusCode: 413 }));
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf8");
        resolve(raw ? JSON.parse(raw) : {});
      } catch (_e) {
        reject(Object.assign(new Error("无效的 JSON 请求体"), { statusCode: 400 }));
      }
    });
    req.on("error", reject);
  });
}

async function renderHtmlWithElectron({
  html,
  width = 800,
  height = 600,
  format = "jpeg",
  quality = 92,
  timeout = 30,
  full_page = false,
}) {
  const w = Math.max(1, Math.min(4096, Math.round(Number(width) || 800)));
  const h = Math.max(1, Math.min(8192, Math.round(Number(height) || 600)));
  const fmt = String(format || "jpeg").toLowerCase();
  if (fmt !== "jpeg" && fmt !== "png") {
    throw Object.assign(new Error(`不支持的图片格式: ${fmt}`), { statusCode: 400 });
  }
  const q = Math.max(1, Math.min(100, Math.round(Number(quality) || 92)));
  const timeoutMs = Math.max(1000, Math.round((Number(timeout) || 30) * 1000));

  const tmpFile = path.join(
    os.tmpdir(),
    `qingci-electron-render-${process.pid}-${Date.now()}-${crypto.randomBytes(6).toString("hex")}.html`,
  );
  await fs.promises.writeFile(tmpFile, String(html || "") + ANIMATION_DISABLE_STYLE, "utf8");

  let win = null;
  let timer = null;
  try {
    win = new BrowserWindow({
      width: w,
      height: h,
      show: false,
      frame: false,
      useContentSize: true,
      enableLargerThanScreen: true,
      paintWhenInitiallyHidden: true,
      webPreferences: {
        offscreen: true,
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    });

    const renderPromise = (async () => {
      await win.loadFile(tmpFile);
      // 等待两帧确保字体与布局完成绘制
      await win.webContents.executeJavaScript(
        "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))",
      );
      let targetH = h;
      if (full_page) {
        // 按文档真实高度自适应，彻底避免估算高度偏小导致的底部截断
        const measured = await win.webContents.executeJavaScript(
          "Math.ceil(Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0))",
        );
        targetH = Math.max(1, Math.min(8192, Number(measured) || h));
        if (targetH !== h) {
          win.setContentSize(w, targetH);
          await win.webContents.executeJavaScript(
            "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))",
          );
        }
      }
      const image = await win.webContents.capturePage({ x: 0, y: 0, width: w, height: targetH });
      return fmt === "png" ? image.toPNG() : image.toJPEG(q);
    })();

    const timeoutPromise = new Promise((_resolve, reject) => {
      timer = setTimeout(() => {
        reject(Object.assign(new Error(`HTML 渲染超时（>${timeout}s）`), { statusCode: 504 }));
      }, timeoutMs);
    });

    return await Promise.race([renderPromise, timeoutPromise]);
  } finally {
    if (timer) clearTimeout(timer);
    if (win && !win.isDestroyed()) {
      try {
        win.destroy();
      } catch (_e) {
        /* ignore */
      }
    }
    fs.promises.unlink(tmpFile).catch(() => {});
  }
}

/**
 * 启动本地 HTML 渲染桥接服务。
 * @returns {Promise<{ url: string, token: string, close: () => void }>}
 */
function startRenderServer() {
  const token = crypto.randomBytes(32).toString("hex");
  const expectedAuth = `Bearer ${token}`;

  const server = http.createServer(async (req, res) => {
    try {
      const auth = req.headers.authorization || "";
      if (!constantTimeEquals(auth, expectedAuth)) {
        res.writeHead(401, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: "unauthorized" }));
        return;
      }

      if (req.method === "GET" && req.url === "/health") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ ok: true, engine: "electron" }));
        return;
      }

      if (req.method === "POST" && req.url === "/render") {
        const body = await readJsonBody(req, MAX_BODY_BYTES);
        const fmt = String(body.format || "jpeg").toLowerCase();
        const buf = await renderHtmlWithElectron({
          html: body.html,
          width: body.width,
          height: body.height,
          format: fmt,
          quality: body.quality,
          timeout: body.timeout,
          full_page: Boolean(body.full_page),
        });
        res.writeHead(200, {
          "Content-Type": fmt === "png" ? "image/png" : "image/jpeg",
          "Content-Length": buf.length,
        });
        res.end(buf);
        return;
      }

      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: "not_found" }));
    } catch (err) {
      const code = (err && err.statusCode) || 500;
      if (!res.headersSent) {
        res.writeHead(code, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: String((err && err.message) || err) }));
      }
    }
  });

  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      const port = typeof addr === "object" && addr ? addr.port : 0;
      resolve({
        url: `http://127.0.0.1:${port}/render`,
        token,
        close: () => {
          try {
            server.close();
          } catch (_e) {
            /* ignore */
          }
        },
      });
    });
  });
}

module.exports = { startRenderServer };
