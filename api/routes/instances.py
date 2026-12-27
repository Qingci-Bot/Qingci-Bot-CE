# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""实例管理接口

GET    /api/instances           列出全部实例（含当前运行实例标记）
POST   /api/instances           创建实例
DELETE /api/instances/{name}    删除实例
POST   /api/instances/{name}/start  重启到指定实例
"""

from __future__ import annotations

import json
import logging
import os
import sys

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from api.audit import record_audit
from api.auth import require_auth
from bot.instances import (
    create_instance,
    delete_instance,
    get_instance,
    instance_adapters,
    instance_disk_usage,
    instance_path,
    is_valid_name,
    list_instances,
    rename_instance,
)
from bot.paths import data_root, instances_dir
from desktop.py.relaunch import spawn_relaunch

logger = logging.getLogger("qingci-bot.api.instances")

# 与 Electron 壳（desktop/electron/src/main.js）约定的机器可读重启信号：
# \x1eQINGCI_RELAUNCH <json 目标启动参数>\x1e。后端收到切换/重启请求时不采用
# detached 助手进程重拉 python，而是让 Electron 壳终止当前后端并按参数重新拉起。
RS = "\x1e"


def _request_relaunch(args: list[str]) -> None:
    """请求重启到目标实例。

    桌面壳（Electron --backend）：向 stdout 打印 RELAUNCH 信号，由 Electron 终止
    当前后端并按 args 重新拉起，丝滑切换（壳进程不退出）。
    CLI / headless：沿用 detached 助手进程（desktop/py/relaunch.py），等待旧进程退出后
    拉起目标实例；此路径对前端与 supervisor 完全透明。
    """
    if "--backend" in sys.argv:
        print(f"{RS}QINGCI_RELAUNCH {json.dumps(args)}{RS}", flush=True)
        return
    spawn_relaunch(args)


router = APIRouter()


def _current_instance_name() -> str | None:
    """推断当前运行实例名：data_root() 归属到 instances/<name>/data 时返回其名"""
    root = data_root().resolve()
    for inst in list_instances():
        if (instance_path(inst.name) / "data").resolve() == root:
            return inst.name
    return None


def _build_start_args(name: str) -> list[str]:
    """构造重启到指定实例的应用参数（保留无Bot/监听地址/端口/数据目录/配置等标志）"""
    args = ["--instance", name]
    # 桌面壳（Electron --backend）重启由 Electron 接手（见 _request_relaunch），
    # 无需在此附加 --desktop；CLI 模式亦然（--desktop 已被移除）。
    if "--no-bot" in sys.argv:
        args.append("--no-bot")
    # 透传带值标志：支持 `--flag value` 与 `--flag=value` 两种写法
    for flag in ("--host", "--port", "--data-dir", "--config"):
        if flag in sys.argv:
            i = sys.argv.index(flag)
            if i + 1 < len(sys.argv):
                args += [flag, sys.argv[i + 1]]
        else:
            for tok in sys.argv:
                if tok.startswith(flag + "="):
                    args.append(tok)
                    break
    return args


@router.get("", dependencies=[Depends(require_auth)])
async def get_instances() -> list[dict]:
    """列出全部实例，running 标记当前运行实例"""
    current = _current_instance_name()
    result = []
    for inst in list_instances():
        info = inst.to_dict()
        info["running"] = inst.name == current
        info["disk_usage"] = instance_disk_usage(inst.name)
        info["adapters"] = instance_adapters(inst.name)
        result.append(info)
    return result


@router.get("/root", dependencies=[Depends(require_auth)])
async def get_instances_root() -> dict:
    """实例根目录的绝对路径。

    用户（尤其是 Linux 包安装后）经常问「实例到底存在哪」：这里是唯一权威来源，
    Web UI 直接展示，避免让人去猜 XDG / QINGCI_DATA_HOME 的解析规则。
    """
    root = instances_dir()
    return {
        "path": str(root),
        "exists": root.exists(),
        "writable": os.access(root, os.W_OK) if root.exists() else False,
    }


class CreateInstanceRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    description: str = Field(default="", max_length=256)
    port: int | None = Field(default=None, ge=1024, le=65535)
    platform: str = Field(
        default="onebot", description="主平台：onebot / onebot12 / telegram / qq / feishu"
    )


@router.post("", dependencies=[Depends(require_auth)], status_code=201)
async def create_new_instance(req: CreateInstanceRequest) -> dict:
    """创建实例（config.yaml 模板 + 按平台覆盖启用开关 + plugins/ + data/）"""
    try:
        inst = create_instance(
            name=req.name,
            description=req.description,
            port=req.port,
            platform=req.platform,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    await record_audit("instance.create", f"创建实例 {req.name}（主平台 {req.platform}）")
    return inst.to_dict()


@router.delete("/{name}", dependencies=[Depends(require_auth)])
async def remove_instance(name: str) -> dict:
    """删除实例（含数据）"""
    if not is_valid_name(name):
        raise HTTPException(status_code=400, detail=f"非法实例名: {name!r}") from None
    if name == _current_instance_name():
        raise HTTPException(status_code=400, detail="不能删除正在运行的实例") from None
    try:
        ok = delete_instance(name)
    except RuntimeError as exc:
        # 并行运行的其他实例进程仍占用该目录（data/.running.lock 的 pid 存活）
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if not ok:
        raise HTTPException(status_code=404, detail=f"实例不存在: {name}") from None
    # 兜底校验残留：delete_instance 内部 rmtree(ignore_errors=True) 可能静默失败
    # （如 Windows 下文件句柄被占用），目录残留时应返回明确错误而非假装成功
    if instance_path(name).exists():
        raise HTTPException(
            status_code=500,
            detail=f"实例 {name} 目录删除失败（可能被其他进程占用），请稍后重试",
        ) from None
    await record_audit("instance.delete", f"删除实例 {name}")
    return {"ok": True}


class RenameInstanceRequest(BaseModel):
    new_name: str = Field(..., min_length=1, max_length=64)


@router.put("/{name}", dependencies=[Depends(require_auth)], response_model=None)
async def rename_existing_instance(name: str, req: RenameInstanceRequest) -> dict | JSONResponse:
    """重命名实例（重命名目录 + 更新元数据）

    支持重命名运行中的实例：当前进程持有打开的 DB，Windows 拒绝重命名含打开
    句柄的目录，因此改为立即退出，由分离的助手进程在旧进程退出（文件锁释放）
    后先改目录名、再拉起新实例。该分支不会返回响应。
    """
    if get_instance(name) is None:
        raise HTTPException(status_code=404, detail=f"实例不存在: {name}") from None
    if req.new_name == name:
        raise HTTPException(status_code=400, detail=f"新名称与当前名称相同: {name}") from None
    if not is_valid_name(req.new_name):
        raise HTTPException(status_code=400, detail=f"非法实例名: {req.new_name!r}") from None
    if get_instance(req.new_name) is not None:
        raise HTTPException(status_code=400, detail=f"实例已存在: {req.new_name}") from None

    is_running = name == _current_instance_name()
    await record_audit("instance.rename", f"实例 {name} 改名为 {req.new_name}")

    if is_running:
        try:
            _request_relaunch(
                ["--rename-dir", name, req.new_name] + _build_start_args(req.new_name)
            )
        except Exception:
            # 派发失败时不退出当前进程，返回错误由前端提示，主流程不受影响
            logger.exception("派发改名重启助手失败，未执行改名")
            raise HTTPException(
                status_code=500, detail="派发改名重启助手失败，请稍后重试"
            ) from None
        # 先返回响应（客户端确认成功）再终止进程完成切换——
        # 直接 os._exit 会中断 HTTP 响应，前端收不到结果
        return JSONResponse(
            content={"ok": True, "message": "正在重启以完成实例改名..."},
            background=BackgroundTask(os._exit, 0),
        )

    rename_instance(name, req.new_name)
    info = get_instance(req.new_name).to_dict()  # type: ignore[union-attr]  # 刚改名，必然存在
    info["running"] = False
    return info


@router.post("/{name}/start", dependencies=[Depends(require_auth)], response_model=None)
async def start_instance(name: str) -> dict | JSONResponse:
    """重启到指定实例（当前进程退出，由分离的助手进程在旧进程退出后拉起目标实例）"""
    if get_instance(name) is None:
        raise HTTPException(status_code=404, detail=f"实例不存在: {name}") from None
    if name == _current_instance_name():
        raise HTTPException(status_code=400, detail="已运行于该实例") from None

    await record_audit("instance.start", f"切换到实例 {name}")
    try:
        _request_relaunch(_build_start_args(name))
    except Exception:
        # 派发失败时不退出当前进程，返回错误由前端提示，主流程不受影响
        logger.exception("派发重启助手失败，未切换实例")
        raise HTTPException(status_code=500, detail="派发重启助手失败，请稍后重试") from None

    # 先返回响应（客户端确认成功）再终止进程，释放实例互斥量让新进程接管——
    # 直接 os._exit 会中断 HTTP 响应，前端收不到结果
    return JSONResponse(
        content={"ok": True, "message": "正在重启以切换到目标实例..."},
        background=BackgroundTask(os._exit, 0),
    )
