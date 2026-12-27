# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""PluginWatcher 单元测试：目录快照、路径映射、热重载、失败重试与去重"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from bot.plugin.watcher import PluginWatcher


def _make_manager() -> tuple[SimpleNamespace, list[str], list[str]]:
    reloaded: list[str] = []
    retried: list[str] = []
    loaded: set[str] = set()

    async def _reload(name: str, _bot: Any) -> None:
        reloaded.append(name)

    async def _load_external(mod: str, _bot: Any) -> bool:
        retried.append(mod)
        return True

    mgr = SimpleNamespace(
        _load_errors={},
        get=lambda name: object() if name in loaded else None,
        reload=_reload,
        load_external=_load_external,
        _loaded=loaded,
    )
    return mgr, reloaded, retried


def test_snapshot_dir_and_plugin_name_mapping(tmp_path):
    """不存在目录返回空快照；路径到插件名映射覆盖目录型、单文件、子模块与非 py"""
    missing = tmp_path / "nope"
    mgr, _, _ = _make_manager()
    watcher = PluginWatcher(mgr, SimpleNamespace(), missing, interval=0.1)
    assert watcher._interval == 0.5
    assert watcher._snapshot_dir() == {}

    pdir = tmp_path / "plugins"
    (pdir / "foo").mkdir(parents=True)
    init_file = pdir / "foo" / "__init__.py"
    helper_file = pdir / "foo" / "helper.py"
    single_file = pdir / "bar.py"
    txt_file = pdir / "note.txt"
    for f in (init_file, helper_file, single_file, txt_file):
        f.write_text("# test\n", encoding="utf-8")

    w = PluginWatcher(mgr, SimpleNamespace(), pdir, interval=2.0)
    snap = w._snapshot_dir()
    assert str(init_file) in snap
    assert str(helper_file) in snap
    assert str(single_file) in snap
    assert str(txt_file) not in snap

    assert w._plugin_name_from_path(str(init_file)) == "foo"
    assert w._plugin_name_from_path(str(single_file)) == "bar"
    assert w._plugin_name_from_path(str(helper_file)) is None
    assert w._plugin_name_from_path(str(txt_file)) is None


async def test_reload_plugin_loaded_retry_and_errors(tmp_path):
    """已加载触发 reload；失败记录在 _load_errors 时触发 retry；异常隔离"""
    pdir = tmp_path / "plugins"
    pdir.mkdir()
    mgr, reloaded, retried = _make_manager()
    w = PluginWatcher(mgr, SimpleNamespace(), pdir)

    # 无关子模块路径直接忽略
    await w._reload_plugin(str(pdir / "foo" / "helper.py"))
    assert reloaded == [] and retried == []

    # 既未加载又不在 _load_errors → 忽略
    await w._reload_plugin(str(pdir / "unknown.py"))
    assert reloaded == [] and retried == []

    # 已加载插件 → reload
    mgr._loaded.add("alpha")
    await w._reload_plugin(str(pdir / "alpha" / "__init__.py"))
    assert reloaded == ["alpha"]

    # reload 抛异常被捕获隔离
    async def _boom_reload(_name: str, _bot: Any) -> None:
        raise RuntimeError("reload error")

    mgr.reload = _boom_reload
    await w._reload_plugin(str(pdir / "alpha" / "__init__.py"))

    # 此前加载失败（_load_errors）→ 重试加载成功 / 失败 / 异常
    mgr._load_errors["beta"] = "SyntaxError"
    await w._reload_plugin(str(pdir / "beta.py"))
    assert retried == ["plugins.beta"]

    async def _fail_load(mod: str, _bot: Any) -> bool:
        retried.append(mod)
        return False

    mgr.load_external = _fail_load
    await w._reload_plugin(str(pdir / "beta.py"))
    assert retried == ["plugins.beta", "plugins.beta"]

    async def _boom_load(_mod: str, _bot: Any) -> bool:
        raise RuntimeError("import boom")

    mgr.load_external = _boom_load
    await w._reload_plugin(str(pdir / "beta.py"))


async def test_watcher_lifecycle_detects_new_and_modified_once(tmp_path, monkeypatch):
    """新增文件仅触发一次重载（防重复触发回归），异常不中断轮询，start 幂等且 stop 清理任务"""
    pdir = tmp_path / "plugins"
    pdir.mkdir()
    mgr, reloaded, _ = _make_manager()
    mgr._loaded.update({"existing", "brand_new"})
    existing = pdir / "existing.py"
    existing.write_text("v = 1\n", encoding="utf-8")

    w = PluginWatcher(mgr, SimpleNamespace(), pdir, interval=0.5)
    tick = 0
    done = asyncio.Event()

    async def _fast_sleep(_sec: float) -> None:
        nonlocal tick
        tick += 1
        if tick == 1:
            # 模拟新增文件
            (pdir / "brand_new.py").write_text("x = 1\n", encoding="utf-8")
        elif tick == 2:
            # 模拟修改已有文件（确保 mtime_ns 变化）
            st = existing.stat()
            existing.write_text("v = 2\n", encoding="utf-8")
            import os

            os.utime(existing, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        elif tick == 3:
            # 模拟快照抛异常不崩溃
            orig = w._snapshot_dir

            def _boom() -> dict[str, int]:
                w._snapshot_dir = orig  # type: ignore[method-assign]
                raise OSError("temp io error")

            w._snapshot_dir = _boom  # type: ignore[method-assign]
        else:
            done.set()
            await asyncio.sleep(3600) if False else await asyncio.Event().wait()

    monkeypatch.setattr("bot.plugin.watcher.asyncio.sleep", _fast_sleep)

    await w.start()
    first_task = w._task
    await w.start()  # 幂等
    assert w._task is first_task

    await asyncio.wait_for(done.wait(), timeout=2.0)
    await w.stop()
    assert w._task is None
    assert w._running is False
    # 关键断言：新增文件仅触发一次，修改文件仅触发一次
    assert reloaded.count("brand_new") == 1
    assert reloaded.count("existing") == 1
