# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""PluginWebMixin 与 _AuthStaticFiles 单元测试"""

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional, Union

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from bot.plugin.manager import PluginManager
from bot.plugin.manager_web import (
    _annotation_json_type,
    _AuthStaticFiles,
    _schema_from_annotations,
)

os.environ.setdefault("QINGCI_TEST", "1")


def _make_static_dir(tmp_path: Path, name: str = "web", body: str = "<h1>ok</h1>") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text(body, encoding="utf-8")
    return d


async def _run_asgi(app: Any, scope: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
    sent: list[dict[str, Any]] = []

    async def _receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def _send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(scope, _receive, _send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode().lower(): v.decode() for k, v in start.get("headers", [])}
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], headers, body


def _http_scope(
    path: str = "/",
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
    query: bytes = b"",
    client_host: str = "127.0.0.1",
) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "headers": headers or [],
        "client": (client_host, 12345),
        "server": ("127.0.0.1", 8000),
    }


# ──────────────────────────────────────────────────────────────────
# _AuthStaticFiles 鉴权与 CSP
# ──────────────────────────────────────────────────────────────────


async def test_auth_static_files_with_api_key(tmp_path, monkeypatch):
    """配置 api_key 时校验 X-API-Key 或 ?token=，并注入 CSP"""
    import api.auth as auth_mod

    monkeypatch.setattr(auth_mod, "_get_configured_api_key", lambda: "my-secret")
    static = _AuthStaticFiles(directory=str(_make_static_dir(tmp_path)), html=True)

    # 缺 key → 401
    status, _, _ = await _run_asgi(static, _http_scope("/index.html"))
    assert status == 401

    # 错 key → 401
    status, _, _ = await _run_asgi(
        static, _http_scope("/index.html", headers=[(b"x-api-key", b"wrong")])
    )
    assert status == 401

    # X-API-Key 头 → 200 + CSP
    status, headers, body = await _run_asgi(
        static, _http_scope("/index.html", headers=[(b"x-api-key", b"my-secret")])
    )
    assert status == 200
    assert b"<h1>ok</h1>" in body
    assert "frame-ancestors 'self'" in headers.get("content-security-policy", "")

    # ?token= 查询参数 → 200 + CSP
    status, headers, _ = await _run_asgi(
        static, _http_scope("/index.html", query=b"token=my-secret")
    )
    assert status == 200
    assert "content-security-policy" in headers


async def test_auth_static_files_loopback_origin_and_fail_closed(tmp_path, monkeypatch):
    """未配置 api_key 时仅放行环回来源且 Origin 为环回；配置异常 fail-closed"""
    import api.auth as auth_mod

    static = _AuthStaticFiles(directory=str(_make_static_dir(tmp_path)), html=True)

    monkeypatch.setattr(auth_mod, "_get_configured_api_key", lambda: "")

    # 环回无 Origin → 200
    status, _, _ = await _run_asgi(static, _http_scope("/index.html", client_host="127.0.0.1"))
    assert status == 200

    # 环回 + 环回 Origin → 200
    status, _, _ = await _run_asgi(
        static,
        _http_scope(
            "/index.html",
            client_host="127.0.0.1",
            headers=[(b"origin", b"http://127.0.0.1:5173")],
        ),
    )
    assert status == 200

    # 非环回客户端 → 401
    status, _, _ = await _run_asgi(static, _http_scope("/index.html", client_host="192.168.1.10"))
    assert status == 401

    # 环回但跨站 Origin → 401
    status, _, _ = await _run_asgi(
        static,
        _http_scope(
            "/index.html",
            client_host="127.0.0.1",
            headers=[(b"origin", b"https://evil.example")],
        ),
    )
    assert status == 401

    # 配置读取失败（返回 None）→ fail-closed 401
    monkeypatch.setattr(auth_mod, "_get_configured_api_key", lambda: None)
    status, _, _ = await _run_asgi(static, _http_scope("/index.html", client_host="127.0.0.1"))
    assert status == 401


async def test_auth_static_files_preserves_existing_csp_and_passthrough(tmp_path, monkeypatch):
    """内层已有 CSP 头时不覆盖；非 HTTP scope 直接透传"""
    import api.auth as auth_mod

    monkeypatch.setattr(auth_mod, "_get_configured_api_key", lambda: "")
    static = _AuthStaticFiles(directory=str(_make_static_dir(tmp_path)), html=True)

    called_scopes: list[str] = []

    async def _fake_inner(scope: dict[str, Any], receive: Any, send: Any) -> None:
        called_scopes.append(scope["type"])
        if scope["type"] == "http":
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-security-policy", b"default-src 'none'")],
                }
            )
            await send({"type": "http.response.body", "body": b"custom"})

    static._inner = _fake_inner  # type: ignore[assignment]

    status, headers, _ = await _run_asgi(static, _http_scope("/"))
    assert status == 200
    assert headers["content-security-policy"] == "default-src 'none'"

    await static({"type": "lifespan"}, None, None)
    assert "lifespan" in called_scopes


# ──────────────────────────────────────────────────────────────────
# _annotation_json_type & _schema_from_annotations
# ──────────────────────────────────────────────────────────────────


def test_annotation_json_type_and_schema_from_annotations():
    assert _annotation_json_type(bool) == "boolean"
    assert _annotation_json_type(int) == "integer"
    assert _annotation_json_type(float) == "number"
    assert _annotation_json_type(str) == "string"
    assert _annotation_json_type(list) == "array"
    assert _annotation_json_type(dict) == "object"
    assert _annotation_json_type(Optional[int]) == "integer"  # noqa: UP045
    assert _annotation_json_type(Union[float, None]) == "number"  # noqa: UP007
    assert _annotation_json_type(object) == "string"

    class PlainCfg:
        flag: bool
        count: int
        ratio: float | None
        items: list
        _hidden: str

    schema = _schema_from_annotations(PlainCfg)
    assert schema["type"] == "object"
    assert set(schema["properties"].keys()) == {"flag", "count", "ratio", "items"}
    assert schema["properties"]["flag"]["type"] == "boolean"
    assert schema["properties"]["count"]["type"] == "integer"
    assert schema["properties"]["ratio"]["type"] == "string"
    assert schema["properties"]["items"]["type"] == "array"


# ──────────────────────────────────────────────────────────────────
# PluginWebMixin：页面挂载、Schema、配置读写脱敏
# ──────────────────────────────────────────────────────────────────


def test_plugin_pages_mount_idempotent_and_remove(tmp_path, monkeypatch):
    """多页面挂载路径区分、get_plugin_pages 隐藏 static_dir、重复挂载幂等、卸载摘除路由"""
    import api.auth as auth_mod

    monkeypatch.setattr(auth_mod, "_get_configured_api_key", lambda: "")

    d0 = _make_static_dir(tmp_path, "web0", "<h1>page0</h1>")
    d1 = _make_static_dir(tmp_path, "web1", "<h1>page1</h1>")
    pm = PluginManager()
    plugin = SimpleNamespace(
        name="demo",
        _pages=[
            {"title": "主页", "icon": "🏠", "static_dir": str(d0)},
            {"title": "副页", "icon": "📄", "static_dir": str(d1)},
        ],
    )
    pm._collect_plugin_pages(plugin)  # type: ignore[arg-type]

    pages = pm.get_plugin_pages("demo")
    assert pages == [
        {"title": "主页", "icon": "🏠", "url": "/api/plugin-data/demo"},
        {"title": "副页", "icon": "📄", "url": "/api/plugin-data/demo/1"},
    ]
    assert pm.get_plugin_pages("missing") == []

    app = FastAPI()
    pm.set_web_app(app)
    route_count = len(app.routes)
    pm.set_web_app(app)  # 幂等
    assert len(app.routes) == route_count

    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        r0 = client.get("/api/plugin-data/demo/")
        r1 = client.get("/api/plugin-data/demo/1/")
        assert r0.status_code == 200 and "page0" in r0.text
        assert r1.status_code == 200 and "page1" in r1.text

    pm._remove_plugin_pages("demo")
    assert pm.get_plugin_pages("demo") == []
    assert not any(getattr(r, "path", "").startswith("/api/plugin-data/demo") for r in app.routes)


def test_get_config_schema_variants():
    """覆盖缺失插件、无 Config、Pydantic 模型、普通注解类与导出异常回退"""
    pm = PluginManager()
    assert pm.get_config_schema("missing") is None

    class NoCfg:
        pass

    pm._plugins["nocfg"] = NoCfg()  # type: ignore[assignment]
    assert pm.get_config_schema("nocfg") is None

    class WithPydantic:
        class Config(BaseModel):
            greeting: str = Field(default="hi", description="问候语")
            limit: int = 5

    pm._plugins["pyd"] = WithPydantic()  # type: ignore[assignment]
    schema = pm.get_config_schema("pyd")
    assert schema is not None
    assert "greeting" in schema["properties"]
    assert schema["properties"]["limit"]["default"] == 5

    class PlainCfgPlugin:
        class Config:
            enabled: bool
            label: str

    pm._plugins["plain"] = PlainCfgPlugin()  # type: ignore[assignment]
    plain_schema = pm.get_config_schema("plain")
    assert plain_schema is not None
    assert plain_schema["properties"]["enabled"]["type"] == "boolean"

    class BrokenSchemaPlugin:
        class Config:
            count: int

            @classmethod
            def model_json_schema(cls) -> dict[str, Any]:
                raise RuntimeError("boom")

    pm._plugins["broken"] = BrokenSchemaPlugin()  # type: ignore[assignment]
    fallback = pm.get_config_schema("broken")
    assert fallback is not None
    assert fallback["properties"]["count"]["type"] == "integer"


async def test_get_and_update_config_masks_and_preserves_secrets():
    """配置读取脱敏敏感字段；更新提交空值保留原密钥，提交新值覆盖并重载"""
    pm = PluginManager()
    assert pm.get_config_values("missing") == {}
    assert await pm.update_config("missing", {"a": 1}, SimpleNamespace()) is False

    class CfgModel(BaseModel):
        greeting: str = "hello"
        api_key: str = ""
        token: str = ""

    plugin = SimpleNamespace(name="cfgp", plugin_config=None)
    pm._plugins["cfgp"] = plugin  # type: ignore[assignment]
    assert pm.get_config_values("cfgp") == {}

    # dict 形式配置脱敏
    plugin.plugin_config = {"greeting": "yo", "secret": "s1", "password": ""}
    vals_dict = pm.get_config_values("cfgp")
    assert vals_dict == {"greeting": "yo", "secret": "", "password": ""}

    # Pydantic 配置脱敏
    plugin.plugin_config = CfgModel(greeting="hi", api_key="k-old", token="t-old")
    vals = pm.get_config_values("cfgp")
    assert vals == {"greeting": "hi", "api_key": "", "token": ""}

    saved: dict[str, Any] = {}
    reloaded: list[str] = []

    async def _fake_load(p: Any, _bot: Any) -> None:
        reloaded.append(p.name)

    pm._load_plugin_config = _fake_load
    fake_bot = SimpleNamespace(
        config=SimpleNamespace(set_plugin_config=lambda name, data: saved.update({name: data}))
    )

    # 提交空 api_key 与 None token → 保留旧密钥
    ok = await pm.update_config(
        "cfgp", {"greeting": "updated", "api_key": "", "token": None}, fake_bot
    )
    assert ok is True
    assert saved["cfgp"] == {"greeting": "updated", "api_key": "k-old", "token": "t-old"}
    assert reloaded == ["cfgp"]

    # 提交非空新密钥 → 覆盖
    ok2 = await pm.update_config("cfgp", {"api_key": "k-new"}, fake_bot)
    assert ok2 is True
    assert saved["cfgp"]["api_key"] == "k-new"

    # 内部异常返回 False
    def _boom(_name: str, _data: dict[str, Any]) -> None:
        raise RuntimeError("disk full")

    fake_bot.config.set_plugin_config = _boom
    assert await pm.update_config("cfgp", {"greeting": "fail"}, fake_bot) is False
