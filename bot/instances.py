# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""实例管理：多实例（完全自包含目录）的扫描、创建、删除与元数据读写

每个实例 = instances/<name>/ 自包含目录：
    instance.json   # 元数据：名称、端口、描述、创建时间
    config.yaml     # 该实例专属配置
    plugins/        # 该实例专属插件代码
    data/           # 可写数据根（DB/日志/插件数据，即 data_root()）

实例与运行进程解耦：本模块只负责磁盘上的实例目录管理，
不持有运行状态。运行实例判定由上层（当前进程 data_root 归属）提供。

> 与 `desktop/py/single_instance.py` 的「单实例」区分：本模块指**数据级多实例**
> （每个实例一个自包含目录，可用不同 --data-dir 并行运行）；
> `desktop/py/single_instance.py` 指**进程级单例互斥**（同数据目录只允许一个进程）。
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import yaml

from .paths import app_root, instances_dir

INSTANCE_META = "instance.json"
DEFAULT_PORT = 8080
DEFAULT_INSTANCE_NAME = "default"
DEFAULT_PLATFORM = "onebot"

# 进程运行锁文件名（位于实例 data/ 下，由 API lifespan 启动时写入、
# 关闭时删除；内容为 pid）。删除实例前据此判断是否有存活进程占用，
# 防止删掉正在运行实例的数据目录（审阅发现：原实现只挡当前实例）。
RUNNING_LOCK = ".running.lock"

# 端口分配/占用临界区锁：create_instance 的「计算空闲端口 + 写元数据占用」必须
# 原子，否则并发创建可能分到同一端口（TOCTOU）。
_PORT_ALLOC_LOCK = threading.Lock()

# 实例可绑定的主平台（创建实例时选定，驱动该实例默认启用的适配器）
SUPPORTED_PLATFORMS = ("onebot", "onebot12", "telegram", "qq", "feishu")

# 平台 → 创建实例时对 config.yaml 应用的最小覆盖（仅设启用开关，其余走模板默认）
PLATFORM_DEFAULT_OVERLAY: dict[str, dict] = {
    "onebot": {
        "onebot": {"enabled": True},
        "platforms": {
            "telegram": {"enabled": False},
            "onebot12": {"enabled": False},
            "qq": {"enabled": False},
            "feishu": {"enabled": False},
        },
    },
    "onebot12": {
        "onebot": {"enabled": False},
        "platforms": {
            "telegram": {"enabled": False},
            "onebot12": {"enabled": True},
            "qq": {"enabled": False},
            "feishu": {"enabled": False},
        },
    },
    "telegram": {
        "onebot": {"enabled": False},
        "platforms": {
            "telegram": {"enabled": True},
            "onebot12": {"enabled": False},
            "qq": {"enabled": False},
            "feishu": {"enabled": False},
        },
    },
    "qq": {
        "onebot": {"enabled": False},
        "platforms": {
            "telegram": {"enabled": False},
            "onebot12": {"enabled": False},
            "qq": {"enabled": True},
            "feishu": {"enabled": False},
        },
    },
    "feishu": {
        "onebot": {"enabled": False},
        "platforms": {
            "telegram": {"enabled": False},
            "onebot12": {"enabled": False},
            "qq": {"enabled": False},
            "feishu": {"enabled": True},
        },
    },
}


def _apply_platform_overlay(config_path: Path, platform: str) -> None:
    """按主平台覆盖 config.yaml 的适配器启用开关（缺失字段补齐）

    覆盖采用浅层合并：只写入覆盖中的键，不影响模板已有的其余配置。
    """
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    overlay = PLATFORM_DEFAULT_OVERLAY.get(platform) or {}
    for section, values in overlay.items():
        if not isinstance(values, dict):
            continue
        cur = data.setdefault(section, {})
        if not isinstance(cur, dict):
            cur = data[section] = {}
        for key, val in values.items():
            cur[key] = val
    config_path.write_text(
        yaml.dump(data, allow_unicode=True, default_flow_style=False, sort_keys=False),
        encoding="utf-8",
    )


@dataclass
class InstanceInfo:
    """实例的磁盘形态信息"""

    name: str
    port: int = DEFAULT_PORT
    description: str = ""
    created_at: str = ""
    platform: str = DEFAULT_PLATFORM
    running: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["path"] = str(instance_path(self.name))
        return d


def instance_path(name: str) -> Path:
    """返回实例目录（instances/<name>）"""
    return instances_dir() / name


def is_valid_name(name: str) -> bool:
    """实例名校验：仅允许字母/数字/下划线/连字符，禁止路径穿越与隐藏目录"""
    return bool(name) and all(c.isalnum() or c in "-_" for c in name) and not name.startswith(".")


def _read_meta(path: Path) -> dict:
    meta_file = path / INSTANCE_META
    if meta_file.is_file():
        try:
            data: dict = json.loads(meta_file.read_text(encoding="utf-8"))
            return data
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _write_meta(path: Path, meta: dict) -> None:
    (path / INSTANCE_META).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def update_instance_platform(path: Path, platform: str) -> bool:
    """同步更新实例目录下 instance.json 的主平台标记（向导切换平台后调用）"""
    if platform not in SUPPORTED_PLATFORMS:
        return False
    meta_file = path / INSTANCE_META
    if not meta_file.is_file():
        return False
    meta = _read_meta(path)
    if meta.get("platform") == platform:
        return True
    meta["platform"] = platform
    try:
        _write_meta(path, meta)
        return True
    except OSError:
        return False


def list_instances() -> list[InstanceInfo]:
    """扫描 instances/ 目录，返回全部实例（按名称排序）"""
    root = instances_dir()
    if not root.is_dir():
        return []
    result: list[InstanceInfo] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        meta = _read_meta(entry)
        result.append(
            InstanceInfo(
                name=entry.name,
                port=int(meta.get("port", DEFAULT_PORT)),
                description=meta.get("description", ""),
                created_at=meta.get("created_at", ""),
                platform=meta.get("platform", DEFAULT_PLATFORM),
            )
        )
    return result


def get_instance(name: str) -> InstanceInfo | None:
    path = instance_path(name)
    if not path.is_dir() or not is_valid_name(name):
        return None
    meta = _read_meta(path)
    return InstanceInfo(
        name=name,
        port=int(meta.get("port", DEFAULT_PORT)),
        description=meta.get("description", ""),
        created_at=meta.get("created_at", ""),
        platform=meta.get("platform", DEFAULT_PLATFORM),
    )


def instance_disk_usage(name: str) -> int:
    """实例 data 目录磁盘占用（字节）；目录不存在返回 0"""
    data_dir = instance_path(name) / "data"
    total = 0
    if data_dir.is_dir():
        for p in data_dir.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    return total


def instance_adapters(name: str) -> dict[str, bool]:
    """实例启用的平台适配器摘要（读 config.yaml，异常时返回空）"""
    try:
        data = (
            yaml.safe_load((instance_path(name) / "config.yaml").read_text(encoding="utf-8")) or {}
        )
    except (OSError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    onebot = data.get("onebot") or {}
    platforms = data.get("platforms") or {}
    if not isinstance(platforms, dict):
        platforms = {}
    return {
        "onebot": bool(onebot.get("enabled", True)),
        "onebot12": bool((platforms.get("onebot12") or {}).get("enabled", False)),
        "telegram": bool((platforms.get("telegram") or {}).get("enabled", False)),
        "qq": bool((platforms.get("qq") or {}).get("enabled", False)),
        "feishu": bool((platforms.get("feishu") or {}).get("enabled", False)),
    }


def _next_free_port() -> int:
    """从 8080 起分配未被占用（DB 层面）的端口

    须在 _PORT_ALLOC_LOCK 临界区内调用（由 create_instance 保证）。
    """
    used = {inst.port for inst in list_instances()}
    port = DEFAULT_PORT
    while port in used:
        port += 1
    return port


def create_instance(
    name: str,
    description: str = "",
    port: int | None = None,
    template: Path | None = None,
    platform: str = DEFAULT_PLATFORM,
) -> InstanceInfo:
    """创建实例目录（含 config.yaml 模板、plugins/、data/）

    Args:
        name: 实例名（instances/<name>）
        description: 描述
        port: 端口；缺省自动分配（≥8081）
        template: config.yaml 模板来源；缺省用 app_root()/config.example.yaml
        platform: 主平台（onebot / onebot12 / telegram / qq），驱动该实例默认启用的适配器

    Returns:
        新建的实例信息

    Raises:
        ValueError: 名称非法、实例已存在或平台不支持
    """
    if not is_valid_name(name):
        raise ValueError(f"非法实例名: {name!r}")
    path = instance_path(name)
    if path.exists():
        raise ValueError(f"实例已存在: {name}")
    if platform not in SUPPORTED_PLATFORMS:
        raise ValueError(f"不支持的主平台: {platform!r}（可选: {', '.join(SUPPORTED_PLATFORMS)}）")

    # 端口须在目录创建前分配：list_instances() 会把已建目录按默认端口计入，
    # 若先 mkdir 再分配会把当前实例误判为占用 8080，导致端口 +1 偏移。
    # 分配 + 写元数据占用全程持锁，避免并发创建分到同一端口（TOCTOU）。
    with _PORT_ALLOC_LOCK:
        if port is not None:
            used_ports = {inst.port for inst in list_instances()}
            if port in used_ports:
                raise ValueError(f"端口 {port} 已被其他实例占用")
        else:
            port = _next_free_port()

        path.mkdir(parents=True, exist_ok=True)

        # config.yaml：从模板复制，再按主平台覆盖适配器启用开关
        src = template or (app_root() / "config.example.yaml")
        if src.is_file():
            (path / "config.yaml").write_bytes(src.read_bytes())
        _apply_platform_overlay(path / "config.yaml", platform)

        # plugins/ 与 data/ 目录
        (path / "plugins").mkdir(exist_ok=True)
        (path / "data").mkdir(exist_ok=True)

        created_at = datetime.now().isoformat(timespec="seconds")
        meta = {
            "name": name,
            "port": port,
            "description": description,
            "created_at": created_at,
            "platform": platform,
        }
        _write_meta(path, meta)
    return InstanceInfo(
        name=name,
        port=port,
        description=description,
        created_at=created_at,
        platform=platform,
    )


def delete_instance(name: str) -> bool:
    """删除实例目录（含数据）。返回 False 表示实例不存在或名称非法。

    Raises:
        RuntimeError: 实例正被存活进程占用（data/.running.lock 的 pid 仍活着）。
    """
    if not is_valid_name(name):
        return False
    path = instance_path(name)
    if not path.is_dir():
        return False
    if is_instance_running(name):
        raise RuntimeError(f"实例 {name} 正在运行，请先停止对应进程再删除")
    shutil.rmtree(path, ignore_errors=True)
    return True


def _pid_alive(pid: int) -> bool:
    """探测进程是否存活（跨平台 best-effort）"""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid
            )
        except Exception:
            return False
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # 进程存在但属其他用户
    except OSError:
        return False
    return True


def is_instance_running(name: str) -> bool:
    """判断实例是否有存活进程占用（best-effort）

    依据 data/.running.lock 中的 pid 做存活探测；锁文件缺失/损坏/
    pid 已死亡均视为未运行（崩溃残留不阻塞删除）。
    """
    lock = instance_path(name) / "data" / RUNNING_LOCK
    try:
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    pid = data.get("pid") if isinstance(data, dict) else None
    return isinstance(pid, int) and _pid_alive(pid)


def rename_instance(old_name: str, new_name: str) -> InstanceInfo:
    """将实例 old_name 改名为 new_name（重命名目录 + 更新元数据）

    Args:
        old_name: 现有实例名
        new_name: 新实例名（须合法且不与已有实例冲突）

    Returns:
        改名后的实例信息

    Raises:
        ValueError: 名称非法、实例不存在或新名已存在
    """
    if not is_valid_name(new_name):
        raise ValueError(f"非法实例名: {new_name!r}")
    if get_instance(old_name) is None:
        raise ValueError(f"实例不存在: {old_name}")
    new_path = instance_path(new_name)
    if new_path.exists():
        raise ValueError(f"实例已存在: {new_name}")

    old_path = instance_path(old_name)
    old_path.rename(new_path)

    # 更新 instance.json 中的 name 字段（无元数据文件时跳过）
    meta = _read_meta(new_path)
    if meta:
        meta["name"] = new_name
        _write_meta(new_path, meta)

    return get_instance(new_name)  # type: ignore[return-value]  # 刚改名，必然存在


def default_instance_name() -> str | None:
    """返回默认实例名：显式 default 实例优先，否则取名称排序后的第一个；无实例返回 None"""
    insts = list_instances()
    if not insts:
        return None
    for inst in insts:
        if inst.name == DEFAULT_INSTANCE_NAME:
            return inst.name
    return insts[0].name


def ensure_default_instance() -> InstanceInfo:
    """确保至少存在一个实例，返回默认实例；无任何实例时自动创建 default"""
    name = default_instance_name()
    if name is None:
        return create_instance(DEFAULT_INSTANCE_NAME, description="默认实例")
    inst = get_instance(name)
    return inst  # type: ignore[return-value]  # 由 default_instance_name 保证存在


def default_config_path() -> Path:
    """返回默认实例的 config.yaml 路径（无全局模式）

    供 API 鉴权/配置接口在未显式指定 --config 时定位配置，保证配置始终落在
    实例自包含目录内，绝不回退到根级 app_root()/config.yaml。
    """
    name = default_instance_name()
    if name:
        return instance_path(name) / "config.yaml"
    return app_root() / "config.yaml"
