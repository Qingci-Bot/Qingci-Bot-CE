# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""API 端点测试（使用 FastAPI TestClient）"""

import os
import tempfile
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

# 确保测试加载时不会触发真实 Bot 启动
os.environ.setdefault("QINGCI_TEST", "1")


@pytest.fixture
def test_config():
    """创建临时配置文件"""
    config = {
        "api_key": "test-api-key-123",
        "bot": {
            "admin_users": [],
            "log_json": False,
        },
        "onebot": {
            "host": "127.0.0.1",
            "port": 3001,
            "access_token": "",
        },
        "llm": {
            "provider": "openai",
            "api_url": "https://api.openai.com/v1",
            "api_key": "",
            "model": "gpt-4o-mini",
            "max_tokens": 2048,
            "temperature": 0.7,
            "max_history": 10,
            "max_context_tokens": 4096,
            "timeout": 60,
            "num_retries": 3,
            "enable_tools": False,
            "enable_summary": False,
            "max_tool_rounds": 5,
            "mcp_servers": [],
        },
        "rag": {"enabled": False},
        "scheduler": {"enabled": False},
        "alert": {"enabled": False},
        "rate_limit": {"enabled": False},
        "filter": {"words_file": "data/bad_words.txt"},
        "session_summary": {
            "enabled": False,
            "max_messages": 50,
            "max_tokens": 8192,
            "keep_recent_turns": 10,
            "summary_max_tokens": 512,
        },
        "log": {
            "usage_tracking": True,
            "level": "INFO",
            "log_file_enabled": False,
        },
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
        yaml.dump(config, f)
        path = f.name
    yield path
    try:
        os.unlink(path)
    except OSError:
        pass


@pytest.fixture
def client(test_config):
    """创建测试客户端"""
    from api.auth import set_config_path

    set_config_path(Path(test_config))

    from api.server import create_app

    app = create_app()
    with TestClient(app) as c:
        yield c


def _auth_headers():
    return {"X-API-Key": "test-api-key-123"}


class TestHealthEndpoint:
    """健康检查端点测试"""

    def test_health_returns_200(self, client):
        resp = client.get("/api/bot/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "running" in data


class TestAuthRequired:
    """鉴权测试"""

    def test_no_api_key_returns_401(self, client):
        resp = client.get("/api/config")  # config 路由需要鉴权
        assert resp.status_code == 401

    def test_wrong_api_key_returns_401(self, client):
        resp = client.get("/api/config", headers={"X-API-Key": "wrong-key"})
        assert resp.status_code == 401

    def test_correct_api_key_succeeds(self, client):
        resp = client.get("/api/config", headers=_auth_headers())
        assert resp.status_code == 200
        data = resp.json()
        assert "api_key" in data
        # 敏感字段应被遮蔽
        assert data["api_key"] == "***"


class TestBackupRestore:
    """系统级备份/下载/恢复（monkeypatch db_path 隔离真实数据库）"""

    @staticmethod
    def _fake_db(tmp_path, monkeypatch):
        import sqlite3

        import api.routes.backup as backup_mod

        fake_db = tmp_path / "qingci-bot.db"
        conn = sqlite3.connect(str(fake_db))
        conn.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO t(name) VALUES ('hello')")
        conn.commit()
        conn.close()
        monkeypatch.setattr(backup_mod, "db_path", lambda: fake_db)
        return fake_db

    def test_backup_requires_auth(self, client, tmp_path, monkeypatch):
        self._fake_db(tmp_path, monkeypatch)
        assert client.post("/api/backup/db").status_code == 401
        assert client.get("/api/backup/db/download?filename=x.db").status_code == 401
        assert client.post("/api/backup/restore").status_code == 401

    def test_backup_download_restore_roundtrip(self, client, tmp_path, monkeypatch):
        fake_db = self._fake_db(tmp_path, monkeypatch)
        h = _auth_headers()

        backed = client.post("/api/backup/db", headers=h)
        assert backed.status_code == 200, backed.text
        filename = backed.json()["filename"]
        assert filename.startswith("qingci-bot_") and filename.endswith(".db")

        downloaded = client.get(f"/api/backup/db/download?filename={filename}", headers=h)
        assert downloaded.status_code == 200
        assert downloaded.content[:16] == b"SQLite format 3\x00"

        restored = client.post(
            "/api/backup/restore",
            headers=h,
            files={"file": ("backup.db", downloaded.content, "application/octet-stream")},
        )
        assert restored.status_code == 200, restored.text
        body = restored.json()
        assert body["success"] is True
        assert body["backup_name"].startswith("qingci-bot_")

        # 恢复后的库可正常读取且包含原数据
        import sqlite3

        conn = sqlite3.connect(str(fake_db))
        row = conn.execute("SELECT name FROM t").fetchone()
        conn.close()
        assert row == ("hello",)

    def test_backup_download_rejects_path_traversal(self, client, tmp_path, monkeypatch):
        self._fake_db(tmp_path, monkeypatch)
        h = _auth_headers()
        resp = client.get("/api/backup/db/download?filename=..%2F..%2F..%2Fsecret.db", headers=h)
        assert resp.status_code == 400
        resp2 = client.get("/api/backup/db/download?filename=evil.txt", headers=h)
        assert resp2.status_code == 400

    def test_backup_restore_rejects_invalid_file(self, client, tmp_path, monkeypatch):
        self._fake_db(tmp_path, monkeypatch)
        h = _auth_headers()
        resp = client.post(
            "/api/backup/restore",
            headers=h,
            files={"file": ("fake.db", b"not a sqlite db", "application/octet-stream")},
        )
        assert resp.status_code == 400
        assert "SQLite" in resp.json()["detail"]


class TestBotStatus:
    """Bot 状态端点测试"""

    def test_status_returns_200(self, client):
        resp = client.get("/api/bot/status", headers=_auth_headers())
        assert resp.status_code == 200
        data = resp.json()
        assert "running" in data
        assert "connected" in data
        assert "plugins" in data
        assert isinstance(data["plugins"], list)
        # 插件条目须携带 pages 字段（WebUI 卡片 Web 管理入口按钮依赖）
        for p in data["plugins"]:
            assert "pages" in p and isinstance(p["pages"], list)
        # 平台状态：结构校验；运行中时至少包含默认 onebot 平台
        assert "platforms" in data
        assert isinstance(data["platforms"], list)
        for p in data["platforms"]:
            assert {"name", "display_name", "connected", "last_heartbeat", "self_id"} <= set(
                p.keys()
            )
        if data["running"]:
            assert any(p["name"] == "onebot" for p in data["platforms"])


class TestLogEndpoint:
    """日志端点测试"""

    def test_log_messages_requires_bot(self, client):
        # Bot 未启动时返回 503
        resp = client.get("/api/log/messages", headers=_auth_headers())
        assert resp.status_code == 503

    def test_log_count_requires_bot(self, client):
        # Bot 未启动时返回 503
        resp = client.get("/api/log/messages/count", headers=_auth_headers())
        assert resp.status_code == 503


class TestPluginEndpoint:
    """插件端点测试"""

    def test_plugin_list_returns_503_without_bot(self, client):
        # Bot 未启动时返回 503
        resp = client.get("/api/plugin", headers=_auth_headers())
        assert resp.status_code == 503

    def test_delete_builtin_memory_and_voice_rejected(self, client, monkeypatch):
        """memory / voice 与其他内置插件一样禁止卸载（防止双份白名单漂移）"""
        fake_bot = type("Bot", (), {"plugin_manager": object()})()
        monkeypatch.setattr("api.routes.plugin._get_bot", lambda: fake_bot)
        for name in ("memory", "voice"):
            resp = client.delete(f"/api/plugin/{name}", headers=_auth_headers())
            assert resp.status_code == 400
            assert "不允许删除内置插件" in resp.json()["detail"]


class TestRootRedirect:
    """根路径重定向测试"""

    def test_root_redirects(self, client):
        resp = client.get("/", follow_redirects=False)
        # 可能 307 重定向到 /ui 或 200（无 Web UI 构建产物时）
        assert resp.status_code in (200, 307)


class TestMetricsEndpoint:
    """Prometheus 指标导出端点"""

    def test_requires_auth(self, client):
        resp = client.get("/api/metrics")
        assert resp.status_code == 401

    def test_returns_prometheus_text(self, client):
        resp = client.get("/api/metrics", headers=_auth_headers())
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/plain")
        body = resp.text
        # 未装配 Bot 的测试进程仍应输出 up=0，而不是 500
        assert "qingci_bot_up" in body
        assert "# TYPE" in body


class TestGzipCompression:
    """响应压缩：WebUI 静态资源与较大 JSON 应被 gzip 压缩"""

    def test_large_response_is_compressed(self, client):
        resp = client.get(
            "/api/config",
            headers={**_auth_headers(), "Accept-Encoding": "gzip"},
        )
        assert resp.status_code == 200
        # 配置 JSON 超过 minimum_size(1KB)，应命中压缩
        assert len(resp.content) > 1024
        assert resp.headers.get("content-encoding") == "gzip"


class TestWebUICacheHeaders:
    """Web UI 静态资源缓存头：桌面壳升级后必须能看到新 UI

    StaticFiles 默认不发 Cache-Control，Chromium 启发式缓存会命中上一版
    index.html + bundle 而不 revalidate（1.22.3-rc3 实测：升级后页面仍是
    旧版，保存 payload 缺 platforms.qq）。HTML 必须 no-cache 强制 revalidate，
    带 hash 的 assets 可 immutable。
    """

    def _make_app_with_web(self, tmp_path: Path, monkeypatch):
        """在临时目录伪造一份最小 web/dist，并把 app_root 指过去。

        不能动仓库内真实的 web/dist（构建产物，删了会让本地后端提示未构建）。
        """
        import bot.paths as paths_mod
        from api.server import create_app

        web_dist = tmp_path / "web" / "dist"
        web_dist.mkdir(parents=True)
        (web_dist / "index.html").write_text(
            '<!doctype html><html><head><script src="/ui/assets/index-abc.js"></script>'
            '</head><body><div id="app"></div></body></html>',
            encoding="utf-8",
        )
        assets = web_dist / "assets"
        assets.mkdir()
        (assets / "index-abc.js").write_text("console.log(1)", encoding="utf-8")
        monkeypatch.setattr(paths_mod, "app_root", lambda: tmp_path)
        return create_app()

    def _client(self, tmp_path: Path, monkeypatch):
        from fastapi.testclient import TestClient

        return TestClient(self._make_app_with_web(tmp_path, monkeypatch))

    def test_index_html_is_no_cache(self, tmp_path, monkeypatch):
        client = self._client(tmp_path, monkeypatch)
        resp = client.get("/ui/", follow_redirects=False)
        assert resp.status_code == 200
        assert resp.headers["cache-control"] == "no-cache"

    def test_hashed_assets_are_immutable(self, tmp_path, monkeypatch):
        client = self._client(tmp_path, monkeypatch)
        resp = client.get("/ui/assets/index-abc.js")
        assert resp.status_code == 200
        assert resp.headers["cache-control"] == "public, max-age=31536000, immutable"

    def test_api_responses_are_not_marked_immutable(self, tmp_path, monkeypatch):
        client = self._client(tmp_path, monkeypatch)
        resp = client.get("/api/bot/health")
        assert resp.status_code == 200
        assert "immutable" not in resp.headers.get("cache-control", "")


def test_bot_get_status_includes_capabilities():
    """QingciBot.get_status() 聚合 capabilities 字段（纯内存读取）"""
    from bot.core.bot import QingciBot

    bot = QingciBot()
    status = bot.get_status()
    assert "capabilities" in status
    caps = status["capabilities"]
    assert {"knowledge", "voice", "imagegen", "rate_limit", "filter"} <= set(caps.keys())


def test_ws_chat_tool_events_and_image_validation(monkeypatch):
    """/api/ws/chat 推送 tool 事件、支持合法 data URI 图片并拦截未启用/非法格式"""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from api.server import create_app

    captured_images: list = []

    class _FakeLLM:
        async def chat_stream(
            self,
            *,
            message,
            message_type,
            user_id,
            system_prompt,
            images,
            on_tool_event,
            **kwargs,
        ):
            captured_images.append((message, images))
            await on_tool_event(
                {"phase": "start", "name": "kb_search", "arguments": {"query": "hi"}, "round": 1}
            )
            await on_tool_event(
                {
                    "phase": "end",
                    "name": "kb_search",
                    "arguments": {"query": "hi"},
                    "result": "命中 1 条",
                    "duration_ms": 12.3,
                    "round": 1,
                }
            )
            yield "收到"

    mm_cfg = SimpleNamespace(enabled=False, max_images=2, max_bytes=1024 * 1024)
    fake_bot = SimpleNamespace(
        is_running=True,
        llm=_FakeLLM(),
        config=SimpleNamespace(llm=SimpleNamespace(multimodal=mm_cfg)),
        plugin_manager=SimpleNamespace(get=lambda _name: None, set_web_app=lambda _app: None),
    )
    monkeypatch.setattr("api.server.get_bot", lambda: fake_bot)
    monkeypatch.setattr("api.server._get_configured_api_key", lambda: "test-key")

    with TestClient(create_app()) as client:
        with client.websocket_connect("/api/ws/chat?token=test-key") as ws:
            # 1. 多模态未开启时拒绝图片
            ws.send_json({"message": "看图", "images": ["data:image/png;base64,iVBORw=="]})
            err1 = ws.receive_json()
            assert err1["type"] == "error" and "未启用" in err1["text"]

            # 2. 开启多模态后拒绝非法格式
            mm_cfg.enabled = True
            ws.send_json({"message": "看图", "images": ["https://evil.example/a.png"]})
            err2 = ws.receive_json()
            assert err2["type"] == "error" and "base64" in err2["text"]

            # 3. 合法图片 + 工具事件流式透传
            ws.send_json({"message": "", "images": ["data:image/png;base64,iVBORw=="]})
            m1 = ws.receive_json()
            m2 = ws.receive_json()
            m3 = ws.receive_json()
            m4 = ws.receive_json()
            assert m1["type"] == "tool" and m1["phase"] == "start" and m1["name"] == "kb_search"
            assert m2["type"] == "tool" and m2["phase"] == "end" and m2["duration_ms"] == 12.3
            assert m3 == {"type": "delta", "text": "收到"}
            assert m4 == {"type": "done"}
            assert captured_images == [("请查看并描述这张图片", ["data:image/png;base64,iVBORw=="])]


class TestSecurityHeadersMiddleware:
    """纯 ASGI 安全响应头中间件回归测试（避免 BaseHTTPMiddleware 抛 No response returned）"""

    def test_app_uses_pure_asgi_security_middleware(self):
        from starlette.middleware.base import BaseHTTPMiddleware

        from api.server import _SecurityHeadersMiddleware, create_app

        app = create_app()
        assert any(m.cls is _SecurityHeadersMiddleware for m in app.user_middleware)
        assert not any(
            isinstance(m.cls, type) and issubclass(m.cls, BaseHTTPMiddleware)
            for m in app.user_middleware
        )

    def test_security_headers_injected_on_plugin_static_gzip_and_preserved(self, monkeypatch):
        from api.server import _SecurityHeadersMiddleware, create_app
        from bot.plugin.manager_web import _AuthStaticFiles

        app = create_app()
        app.mount(
            "/api/plugin-data/reminder",
            _AuthStaticFiles(directory="bot/plugin/builtin/reminder/web", html=True),
            name="plugin-static-reminder-0",
        )
        monkeypatch.setattr("api.auth._get_configured_api_key", lambda: "test-key")

        with TestClient(app) as client:
            resp = client.get(
                "/api/plugin-data/reminder/",
                headers={"X-API-Key": "test-key", "Accept-Encoding": "gzip"},
            )
            assert resp.status_code == 200
            assert resp.headers["x-content-type-options"] == "nosniff"
            assert resp.headers["x-frame-options"] == "SAMEORIGIN"
            assert resp.headers["referrer-policy"] == "no-referrer"

        # 已有安全响应头不会被覆盖（setdefault 语义）
        import asyncio

        sent: list[dict] = []

        async def _inner_with_custom_header(scope, receive, send):
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"x-frame-options", b"DENY")],
                }
            )
            await send({"type": "http.response.body", "body": b"ok"})

        async def _run():
            mw = _SecurityHeadersMiddleware(_inner_with_custom_header)

            async def _recv():
                return {"type": "http.disconnect"}

            async def _send(msg):
                sent.append(msg)

            await mw({"type": "http"}, _recv, _send)

        asyncio.run(_run())
        headers = dict(sent[0]["headers"])
        assert headers[b"x-frame-options"] == b"DENY"
        assert headers[b"x-content-type-options"] == b"nosniff"
        assert headers[b"referrer-policy"] == b"no-referrer"

    def test_early_exit_without_response_and_non_http_passthrough(self):
        import asyncio

        from api.server import _SecurityHeadersMiddleware

        called_scopes: list[str] = []

        async def _noop_inner(scope, receive, send):
            called_scopes.append(scope["type"])
            # 模拟客户端在 http.response.start 之前断连/取消，直接返回不发响应

        async def _run():
            mw = _SecurityHeadersMiddleware(_noop_inner)

            async def _recv():
                return {"type": "http.disconnect"}

            async def _send(_msg):
                pass

            await mw({"type": "http"}, _recv, _send)
            await mw({"type": "websocket"}, _recv, _send)
            await mw({"type": "lifespan"}, _recv, _send)

        asyncio.run(_run())
        assert called_scopes == ["http", "websocket", "lifespan"]
