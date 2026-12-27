# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""共享基础组件单元测试：平台公共工具、BuiltinRuntimeMixin、API 依赖辅助"""

from __future__ import annotations

import base64
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.routes._deps import get_bot_or_none, require_bot
from bot.core.platforms.base import (
    EXTRA_PLATFORM_NAMES,
    build_extra_platforms,
    decode_inline_or_file_media,
    guess_mime,
    lru_put,
    stable_hash_id,
)
from bot.core.platforms.onebot12 import OneBot12Adapter
from bot.instances import PLATFORM_DEFAULT_OVERLAY, SUPPORTED_PLATFORMS
from bot.plugin.builtin._runtime import BuiltinRuntimeMixin


def test_stable_hash_id_and_lru_put():
    assert stable_hash_id("u", "") == 0
    a = stable_hash_id("u", "abc")
    assert a == stable_hash_id("u", "abc")
    assert a != stable_hash_id("g", "abc")
    assert 1 <= a <= 0x7FFF_FFFF_FFFF_FFFF

    cache: OrderedDict[str, int] = OrderedDict()
    lru_put(cache, "a", 1, 2)
    lru_put(cache, "b", 2, 2)
    lru_put(cache, "a", 10, 2)
    lru_put(cache, "c", 3, 2)
    assert list(cache.items()) == [("a", 10), ("c", 3)]


def test_guess_mime_and_decode_inline_or_file_media(tmp_path):
    assert guess_mime(b"\x89PNG\r\n\x1a\n123") == "image/png"
    assert guess_mime(b"\xff\xd8\xff123") == "image/jpeg"
    assert guess_mime(b"GIF89a123") == "image/gif"
    assert guess_mime(b"RIFF1234WEBP") == "image/webp"
    assert guess_mime(b"OggS123") == "audio/ogg"
    assert guess_mime(b"ID3123") == "audio/mpeg"
    assert guess_mime(b"unknown", "application/octet-stream") == "application/octet-stream"

    raw = b"hello"
    b64 = base64.b64encode(raw).decode("ascii")
    assert decode_inline_or_file_media(f"base64://{b64}", default_name="x.bin") == (
        raw,
        "x.bin",
        "",
    )
    assert decode_inline_or_file_media(f"data:image/png;base64,{b64}", default_name="img.png") == (
        raw,
        "img.png",
        "image/png",
    )
    f = tmp_path / "sample.png"
    f.write_bytes(raw)
    assert decode_inline_or_file_media(str(f)) == (raw, "sample.png", "image/png")
    assert decode_inline_or_file_media("https://example.com/a.png") is None
    assert decode_inline_or_file_media("/nonexistent/file.png") is None


def test_platform_registry_single_source_and_build_extra():
    assert SUPPORTED_PLATFORMS == ("onebot", *EXTRA_PLATFORM_NAMES)
    assert set(PLATFORM_DEFAULT_OVERLAY.keys()) == set(SUPPORTED_PLATFORMS)
    for target in SUPPORTED_PLATFORMS:
        ov = PLATFORM_DEFAULT_OVERLAY[target]
        assert ov["onebot"]["enabled"] is (target == "onebot")
        for extra in EXTRA_PLATFORM_NAMES:
            assert ov["platforms"][extra]["enabled"] is (target == extra)

    platforms_cfg = SimpleNamespace(
        onebot12=SimpleNamespace(name="onebot12", enabled=True, host="127.0.0.1", port=3002),
        telegram=SimpleNamespace(name="telegram", enabled=False),
        qq=None,
        feishu=SimpleNamespace(name="feishu", enabled=True, app_id="cli_x", app_secret="sec_x"),
    )
    built = build_extra_platforms(platforms_cfg, log_registered=True)
    assert set(built.keys()) == {"onebot12", "feishu"}


async def test_onebot12_call_api_runs_hooks():
    adapter = OneBot12Adapter(enabled=True)
    called: list[tuple[str, dict]] = []

    async def _hook(action: str, params: dict) -> dict:
        called.append((action, dict(params)))
        return {**params, "injected": True}

    adapter.on_api_call(_hook)
    adapter._call = AsyncMock(return_value={"ok": True})  # type: ignore[method-assign]

    res = await adapter.call_api("set_group_ban", {"group_id": 1, "user_id": 2})
    assert res == {"ok": True}
    assert called == [("set_group_ban", {"group_id": 1, "user_id": 2})]
    adapter._call.assert_awaited_once_with(
        "group.ban", {"group_id": 1, "user_id": 2, "injected": True}, 30.0
    )


async def test_builtin_runtime_mixin_tool_lifecycle_and_publish():
    class _FakeRegistry:
        def __init__(self) -> None:
            self.tools: dict[str, object] = {}

        def register(self, name, desc, params, handler, replace=False):
            self.tools[name] = handler

        def unregister(self, name):
            # 刻意不接受 handler 关键字，验证 TypeError 回退分支
            self.tools.pop(name, None)

    class _DummyPlugin(BuiltinRuntimeMixin):
        name = "dummy"

        def __init__(self, registry, bus, scheduler) -> None:
            self.tool_registry = None
            self.bot = SimpleNamespace(tool_registry=registry, event_bus=bus, scheduler=scheduler)
            self.llm = None
            self.scheduler = None
            self.event_bus = None
            self._registered_tools = {}
            self._active = True

        def _is_active(self) -> bool:
            return self._active

        def _register_llm_tools(self) -> None:
            self._register_tool_specs(
                [("demo_tool", "demo", {"type": "object"}, lambda: "ok")],
                label="测试",
            )

    reg = _FakeRegistry()
    bus = SimpleNamespace(publish=AsyncMock())
    sched = object()
    p = _DummyPlugin(reg, bus, sched)

    assert p._resolve_scheduler() is sched
    p._sync_runtime_bindings()
    assert "demo_tool" in reg.tools

    await p._publish("demo.evt", x=1)
    bus.publish.assert_awaited_once_with("demo.evt", x=1)

    p._active = False
    p._sync_runtime_bindings()
    assert reg.tools == {}


def test_api_route_deps():
    def _missing():
        raise RuntimeError("not initialized")

    assert get_bot_or_none(_missing) is None
    with pytest.raises(HTTPException) as exc:
        require_bot(getter=_missing)
    assert exc.value.status_code == 503

    bot_no_db = SimpleNamespace(db=None)
    assert get_bot_or_none(lambda: bot_no_db) is bot_no_db
    with pytest.raises(HTTPException) as exc_db:
        require_bot(getter=lambda: bot_no_db, require_db=True, detail="Bot 未初始化")
    assert exc_db.value.status_code == 503
    assert exc_db.value.detail == "Bot 未初始化"

    bot_ok = SimpleNamespace(db=object())
    assert require_bot(getter=lambda: bot_ok, require_db=True) is bot_ok
