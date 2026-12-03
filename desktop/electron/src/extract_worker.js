// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

"use strict";

/**
 * 后端归档解压工作线程（worker_threads）。
 *
 * 将数百 MB 的 backend.zip 解压移出 Electron 主线程，避免阻塞启动页动画与系统消息循环；
 * 同时在单次打开 AdmZip 实例内完成解压与非 Windows 平台的 Unix 权限位还原，
 * 避免重复把整个归档读入内存两次。
 */

const { parentPort, workerData } = require("worker_threads");
const fs = require("fs");
const path = require("path");
const AdmZip = require("adm-zip");

const { zipPath, dir, isWin } = workerData;

fs.rmSync(dir, { recursive: true, force: true });
fs.mkdirSync(dir, { recursive: true });

const zip = new AdmZip(zipPath);
zip.extractAllTo(dir, true);

let restored = 0;
if (!isWin) {
  const resolvedRoot = path.resolve(dir) + path.sep;
  for (const entry of zip.getEntries()) {
    if (entry.isDirectory) continue;
    const mode = (entry.attr >>> 16) & 0o777;
    if (!mode) continue;
    const target = path.join(dir, entry.entryName);
    // 目录穿越防护：只允许落在解压根内
    if (!path.resolve(target).startsWith(resolvedRoot)) continue;
    fs.chmodSync(target, mode);
    if (mode & 0o111) restored++;
  }
}

parentPort.postMessage({ ok: true, restored });
