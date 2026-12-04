# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""HTML → 图片渲染服务测试

通过 monkeypatch 注入假 playwright，避免测试依赖真实浏览器安装；
同时覆盖「playwright 缺失 / render 关闭」两种不可用降级路径。
"""

import asyncio

import pytest

import bot.html_renderer as hrm
from bot.config import RenderConfig
from bot.html_renderer import (
    HtmlRenderer,
    HtmlRenderError,
    HtmlRenderTimeoutError,
    HtmlRenderUnavailableError,
)

# ──────────────────────────────────────────────────────────────────
# 假 playwright 对象（模拟 async_playwright().start() → chromium.launch()）
# ──────────────────────────────────────────────────────────────────


class FakePage:
    """假页面：记录渲染参数，screenshot 返回固定字节"""

    def __init__(self):
        self.set_content_args: tuple | None = None
        self.screenshot_kwargs: dict | None = None
        self.closed = False

    async def set_content(self, html, wait_until="load"):
        self.set_content_args = (html, wait_until)

    async def screenshot(self, **kwargs):
        self.screenshot_kwargs = kwargs
        return b"fake-image-bytes"

    async def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self):
        self.pages: list[FakePage] = []
        self.closed = False

    async def new_page(self, **kwargs):
        page = FakePage()
        page.new_page_kwargs = kwargs
        self.pages.append(page)
        return page

    async def close(self):
        self.closed = True


class FakeChromium:
    def __init__(self):
        self.browser = FakeBrowser()
        self.launch_kwargs: dict | None = None

    async def launch(self, **kwargs):
        self.launch_kwargs = kwargs
        return self.browser


class FakePlaywright:
    def __init__(self):
        self.chromium = FakeChromium()
        self.stopped = False

    async def stop(self):
        self.stopped = True


class FakeAsyncPlaywright:
    """async_playwright 替代：start() 返回 FakePlaywright（类级注册表便于断言）"""

    instances: list[FakePlaywright] = []

    async def start(self):
        pw = FakePlaywright()
        type(self).instances.append(pw)
        return pw


# ──────────────────────────────────────────────────────────────────
# 辅助
# ──────────────────────────────────────────────────────────────────


def make_renderer(**cfg) -> HtmlRenderer:
    return HtmlRenderer(RenderConfig(**cfg))


def install_fake_playwright(monkeypatch) -> type[FakeAsyncPlaywright]:
    """把 _import_async_playwright 替换为返回 FakeAsyncPlaywright 类的实现"""
    FakeAsyncPlaywright.instances = []
    monkeypatch.setattr(hrm, "_import_async_playwright", lambda: FakeAsyncPlaywright)
    return FakeAsyncPlaywright


# ──────────────────────────────────────────────────────────────────
# 不可用降级路径
# ──────────────────────────────────────────────────────────────────


async def test_render_disabled_raises_unavailable(tmp_path, monkeypatch):
    """render.enabled=False 时渲染直接不可用（即使 playwright 已安装）"""
    install_fake_playwright(monkeypatch)
    renderer = make_renderer(enabled=False)
    with pytest.raises(HtmlRenderUnavailableError, match="已关闭"):
        await renderer.render_html("<html>hi</html>", tmp_path / "a.jpg")


async def test_playwright_missing_probe_and_render(tmp_path, monkeypatch):
    """playwright 未安装：探测返回不可用并给出安装提示，渲染抛不可用错误"""
    monkeypatch.setattr(hrm, "_import_async_playwright", lambda: None)
    renderer = make_renderer()

    assert renderer.is_supported() is False

    result = await renderer.probe()
    assert result["available"] is False
    assert result["playwright_installed"] is False
    assert "playwright" in result["reason"]

    info = renderer.status_info()
    assert info["available"] is False
    assert info["checked"] is True

    with pytest.raises(HtmlRenderUnavailableError, match="playwright"):
        await renderer.render_html("<html>hi</html>", tmp_path / "a.jpg")


async def test_playwright_installed_but_browser_launch_fails(monkeypatch):
    """playwright 已安装但浏览器启动失败：探测标记不可用并给出原因"""
    install_fake_playwright(monkeypatch)

    async def _launch(self, **kwargs):
        raise RuntimeError("Executable doesn't exist")

    monkeypatch.setattr(FakeChromium, "launch", _launch)
    renderer = make_renderer()

    result = await renderer.probe()
    assert result["available"] is False
    assert "Executable" in result["reason"]
    # 启动失败后 playwright 句柄应被清理，避免资源泄漏
    assert renderer._playwright is None


# ──────────────────────────────────────────────────────────────────
# 正常渲染路径
# ──────────────────────────────────────────────────────────────────


async def test_render_writes_file_with_fake_playwright(tmp_path, monkeypatch):
    """成功渲染：写入指定路径，截图参数正确，浏览器复用"""
    fake = install_fake_playwright(monkeypatch)
    renderer = make_renderer()

    out = tmp_path / "nested" / "card.jpg"
    path = await renderer.render_html(
        "<html><body>你好</body></html>",
        out,
        width=960,
        height=540,
        image_format="jpeg",
        quality=80,
    )
    assert path == out
    assert path.read_bytes() == b"fake-image-bytes"

    pw = fake.instances[0]
    assert "--no-sandbox" in pw.chromium.launch_kwargs["args"]
    page = pw.chromium.browser.pages[0]
    assert page.new_page_kwargs["viewport"] == {"width": 960, "height": 540}
    assert page.screenshot_kwargs["type"] == "jpeg"
    assert page.screenshot_kwargs["quality"] == 80
    assert page.screenshot_kwargs["clip"] == {
        "x": 0,
        "y": 0,
        "width": 960,
        "height": 540,
    }
    # 注入禁用动画样式，保证渲染稳定
    assert "animation: none" in page.set_content_args[0]

    # 浏览器实例复用：再次渲染不再重新 launch
    await renderer.render_html("<html>b</html>", tmp_path / "b.jpg")
    assert len(fake.instances) == 1


async def test_render_png_temp_file_defaults(monkeypatch):
    """png 格式 + 省略输出路径：写入临时文件，screenshot 不传 quality"""
    install_fake_playwright(monkeypatch)
    renderer = make_renderer(format="png")

    path = await renderer.render_html("<html>hi</html>", width=100, height=80)
    assert path.suffix == ".png"
    assert path.exists()
    assert path.read_bytes() == b"fake-image-bytes"

    page = renderer._browser.pages[0]
    assert page.screenshot_kwargs["type"] == "png"
    assert "quality" not in page.screenshot_kwargs


async def test_render_scale_factor_from_config(monkeypatch):
    """device_scale_factor 默认取配置值，且可被调用方覆盖"""
    install_fake_playwright(monkeypatch)
    renderer = make_renderer(device_scale_factor=2.0)

    await renderer.render_html("<html>hi</html>")
    assert renderer._browser.pages[0].new_page_kwargs["device_scale_factor"] == 2.0

    await renderer.render_html("<html>hi</html>", width=10, height=10, device_scale_factor=1.0)
    assert renderer._browser.pages[1].new_page_kwargs["device_scale_factor"] == 1.0


async def test_render_full_page_omits_clip(tmp_path, monkeypatch):
    """full_page=True 时截图启用 full_page 且不传固定 clip，避免内容被底部裁切"""
    install_fake_playwright(monkeypatch)
    renderer = make_renderer()

    await renderer.render_html(
        "<html><body>long</body></html>",
        tmp_path / "full.png",
        width=1040,
        height=600,
        image_format="png",
        full_page=True,
    )
    page = renderer._browser.pages[0]
    assert page.screenshot_kwargs["full_page"] is True
    assert "clip" not in page.screenshot_kwargs
    await renderer.close()


# ──────────────────────────────────────────────────────────────────
# 超时与异常
# ──────────────────────────────────────────────────────────────────


async def test_render_timeout(tmp_path, monkeypatch):
    """渲染超时：抛 HtmlRenderTimeoutError 并关闭浏览器（下次自动重建）"""
    install_fake_playwright(monkeypatch)

    async def _hang(self, **kwargs):
        await asyncio.sleep(3600)

    monkeypatch.setattr(FakePage, "screenshot", _hang)
    renderer = make_renderer(timeout=0.05)

    with pytest.raises(HtmlRenderTimeoutError, match="超时"):
        await renderer.render_html("<html>hi</html>", tmp_path / "a.jpg")
    # 超时后浏览器被关闭，句柄清空
    assert renderer._browser is None
    assert renderer._playwright is None


async def test_render_error_rebuilds_browser(tmp_path, monkeypatch):
    """渲染异常：抛 HtmlRenderError（保留根因），关闭浏览器后可再次渲染"""
    fake = install_fake_playwright(monkeypatch)
    renderer = make_renderer()

    original_screenshot = FakePage.screenshot

    async def _boom(self, **kwargs):
        raise RuntimeError("page crashed")

    monkeypatch.setattr(FakePage, "screenshot", _boom)
    with pytest.raises(HtmlRenderError, match="渲染失败") as exc_info:
        await renderer.render_html("<html>hi</html>", tmp_path / "a.jpg")
    assert isinstance(exc_info.value.__cause__, RuntimeError)

    # 浏览器已关闭、句柄清空
    assert renderer._browser is None
    assert renderer._playwright is None

    # 移除故障后，后续渲染自动重建浏览器成功
    monkeypatch.setattr(FakePage, "screenshot", original_screenshot)
    out = await renderer.render_html("<html>ok</html>", tmp_path / "ok.jpg")
    assert out.read_bytes() == b"fake-image-bytes"
    assert renderer._browser is not None
    assert len(fake.instances) == 2  # 第一次故障实例 + 重建实例


# ──────────────────────────────────────────────────────────────────
# 探测缓存与关闭
# ──────────────────────────────────────────────────────────────────


async def test_probe_cached_and_close(monkeypatch):
    """probe 结果缓存，探测完成后立即释放浏览器避免常驻内存；close 幂等"""
    fake = install_fake_playwright(monkeypatch)
    renderer = make_renderer()

    first = await renderer.probe()
    second = await renderer.probe()
    assert first["available"] is True
    assert first == second  # 缓存命中，不重复探测
    assert len(fake.instances) == 1

    # 探测后浏览器已自动关闭释放，不常驻吃内存
    assert renderer._browser is None
    assert renderer._playwright is None
    assert fake.instances[0].chromium.browser.closed is True
    assert fake.instances[0].stopped is True

    # 幂等：重复 close 无副作用
    await renderer.close()


async def test_idle_timeout_auto_closes_and_rebuilds(tmp_path, monkeypatch):
    """渲染后空闲超过 idle_timeout 自动关闭浏览器，下次渲染透明重建"""
    fake = install_fake_playwright(monkeypatch)
    renderer = make_renderer(idle_timeout=0.05)

    await renderer.render_html("<html>1</html>", tmp_path / "1.jpg")
    assert renderer._browser is not None
    assert len(fake.instances) == 1

    # 等待超过空闲超时
    await asyncio.sleep(0.12)
    assert renderer._browser is None
    assert renderer._playwright is None
    assert fake.instances[0].chromium.browser.closed is True
    assert fake.instances[0].stopped is True

    # 再次渲染自动重建新实例
    out = await renderer.render_html("<html>2</html>", tmp_path / "2.jpg")
    assert out.read_bytes() == b"fake-image-bytes"
    assert renderer._browser is not None
    assert len(fake.instances) == 2

    await renderer.close()


async def test_idle_timeout_zero_disables_auto_close(tmp_path, monkeypatch):
    """idle_timeout=0 时禁用空闲自动关闭，浏览器保持常驻直到显式 close"""
    fake = install_fake_playwright(monkeypatch)
    renderer = make_renderer(idle_timeout=0)

    await renderer.render_html("<html>1</html>", tmp_path / "1.jpg")
    assert renderer._idle_task is None
    await asyncio.sleep(0.05)
    assert renderer._browser is not None
    assert fake.instances[0].chromium.browser.closed is False

    await renderer.close()


async def test_invalid_format_and_timeout_param(monkeypatch):
    """非法格式与非法 timeout 参数直接报错（不触碰 playwright）"""
    install_fake_playwright(monkeypatch)
    renderer = make_renderer()
    with pytest.raises(ValueError, match="格式"):
        await renderer.render_html("<html>hi</html>", image_format="webp")
    with pytest.raises(ValueError, match="timeout"):
        await renderer.render_html("<html>hi</html>", timeout=0)


# ──────────────────────────────────────────────────────────────────
# 浏览器生命周期并发安全（_browser_lock）
# ──────────────────────────────────────────────────────────────────


async def test_concurrent_ensure_browser_single_instance(monkeypatch):
    """并发触发浏览器启动：_browser_lock 保证只启动一次、复用同一实例"""
    fake = install_fake_playwright(monkeypatch)
    renderer = make_renderer()

    results = await asyncio.gather(*(renderer._ensure_browser() for _ in range(5)))
    # 所有并发调用返回同一浏览器实例，且底层只 launch 一次
    assert len({id(b) for b in results}) == 1
    assert len(fake.instances) == 1
    assert renderer._browser is results[0]


async def test_concurrent_close_idempotent(monkeypatch):
    """并发 close：互不踩踏，浏览器与 playwright 句柄全部清空"""
    fake = install_fake_playwright(monkeypatch)
    renderer = make_renderer()
    await renderer._ensure_browser()
    assert renderer._browser is not None

    await asyncio.gather(*(renderer.close() for _ in range(3)))
    assert renderer._browser is None
    assert renderer._playwright is None
    assert fake.instances[0].chromium.browser.closed is True
    assert fake.instances[0].stopped is True


async def test_concurrent_ensure_and_close_consistent(monkeypatch):
    """_ensure_browser 与 close 并发：不出现句柄覆盖，最终可重建"""
    install_fake_playwright(monkeypatch)
    renderer = make_renderer()

    async def _flap():
        await renderer._ensure_browser()
        await renderer.close()

    await asyncio.gather(*(_flap() for _ in range(4)))
    # 结束后句柄一致清空；再次渲染可正常重建
    assert renderer._browser is None
    assert renderer._playwright is None

    out = await renderer.render_html("<html>ok</html>")
    assert out.read_bytes() == b"fake-image-bytes"
    assert renderer._browser is not None
    await renderer.close()


# ──────────────────────────────────────────────────────────────────
# 外部渲染桥接（桌面端 Electron 内置 Chromium）
# ──────────────────────────────────────────────────────────────────


class _FakeHttpxResponse:
    def __init__(self, status_code: int, content: bytes = b"", text: str = ""):
        self.status_code = status_code
        self.content = content
        self.text = text


class _FakeAsyncClient:
    """拦截 httpx.AsyncClient 的 GET/POST，便于测试外部渲染桥接"""

    requests: list[tuple[str, str, dict, dict | None]] = []
    next_get: _FakeHttpxResponse | Exception = _FakeHttpxResponse(200, b'{"ok":true}')
    next_post: _FakeHttpxResponse | Exception = _FakeHttpxResponse(200, b"electron-jpeg-bytes")

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, headers=None):
        type(self).requests.append(("GET", url, dict(headers or {}), None))
        if isinstance(type(self).next_get, Exception):
            raise type(self).next_get
        return type(self).next_get

    async def post(self, url, json=None, headers=None):
        type(self).requests.append(("POST", url, dict(headers or {}), json))
        if isinstance(type(self).next_post, Exception):
            raise type(self).next_post
        return type(self).next_post


async def test_external_render_bridge_without_playwright(tmp_path, monkeypatch):
    """未装 playwright 时，配置外部渲染桥接仍可探测并完成渲染"""
    monkeypatch.setattr(hrm, "_import_async_playwright", lambda: None)
    monkeypatch.setenv("QINGCI_HTML_RENDER_URL", "http://127.0.0.1:43210/render")
    monkeypatch.setenv("QINGCI_HTML_RENDER_TOKEN", "secret-token")
    _FakeAsyncClient.requests = []
    _FakeAsyncClient.next_get = _FakeHttpxResponse(200, b'{"ok":true}')
    _FakeAsyncClient.next_post = _FakeHttpxResponse(200, b"electron-jpeg-bytes")
    monkeypatch.setattr(hrm.httpx, "AsyncClient", _FakeAsyncClient)

    renderer = make_renderer()
    assert renderer.is_supported() is True

    probe = await renderer.probe()
    assert probe["available"] is True
    assert probe["playwright_installed"] is False
    assert _FakeAsyncClient.requests[0][0] == "GET"
    assert _FakeAsyncClient.requests[0][1] == "http://127.0.0.1:43210/health"
    assert _FakeAsyncClient.requests[0][2]["Authorization"] == "Bearer secret-token"

    out = tmp_path / "card.jpg"
    path = await renderer.render_html("<html>hi</html>", out, width=640, height=480, quality=85)
    assert path == out
    assert out.read_bytes() == b"electron-jpeg-bytes"
    method, url, headers, payload = _FakeAsyncClient.requests[1]
    assert method == "POST"
    assert url == "http://127.0.0.1:43210/render"
    assert headers["Authorization"] == "Bearer secret-token"
    assert payload is not None
    assert payload["width"] == 640
    assert payload["height"] == 480
    assert payload["quality"] == 85


async def test_external_render_bridge_timeout_and_error(tmp_path, monkeypatch):
    """外部渲染超时（504 / httpx.TimeoutException）与 500 错误映射为对应领域异常"""
    monkeypatch.setattr(hrm, "_import_async_playwright", lambda: None)
    monkeypatch.setenv("QINGCI_HTML_RENDER_URL", "http://127.0.0.1:43210/render")
    monkeypatch.setenv("QINGCI_HTML_RENDER_TOKEN", "secret-token")
    monkeypatch.setattr(hrm.httpx, "AsyncClient", _FakeAsyncClient)

    renderer = make_renderer()

    _FakeAsyncClient.next_post = _FakeHttpxResponse(504, text="timeout")
    with pytest.raises(HtmlRenderTimeoutError, match="超时"):
        await renderer.render_html("<html>hi</html>", tmp_path / "a.jpg")

    _FakeAsyncClient.next_post = hrm.httpx.ReadTimeout("timed out")
    with pytest.raises(HtmlRenderTimeoutError, match="超时"):
        await renderer.render_html("<html>hi</html>", tmp_path / "b.jpg")

    _FakeAsyncClient.next_post = _FakeHttpxResponse(500, text="boom")
    with pytest.raises(HtmlRenderError, match="HTTP 500"):
        await renderer.render_html("<html>hi</html>", tmp_path / "c.jpg")


async def test_external_probe_failure_falls_back_to_playwright(monkeypatch):
    """外部渲染桥接探测失败时回退到本地 Playwright"""
    fake = install_fake_playwright(monkeypatch)
    monkeypatch.setenv("QINGCI_HTML_RENDER_URL", "http://127.0.0.1:43210/render")
    monkeypatch.setenv("QINGCI_HTML_RENDER_TOKEN", "secret-token")
    _FakeAsyncClient.next_get = _FakeHttpxResponse(503, text="down")
    monkeypatch.setattr(hrm.httpx, "AsyncClient", _FakeAsyncClient)

    renderer = make_renderer()
    probe = await renderer.probe()
    assert probe["available"] is True
    assert probe["playwright_installed"] is True
    assert len(fake.instances) == 1
    assert renderer._browser is None  # 探测完仍立即释放


def test_pack_backend_excludes_playwright_browser_by_default(tmp_path):
    """pack_backend 默认跳过 ms-playwright 与 playwright driver，--include-browser 可保留"""
    import importlib.util
    import zipfile
    from pathlib import Path

    script_path = Path(__file__).resolve().parent.parent / "scripts" / "pack_backend.py"
    spec = importlib.util.spec_from_file_location("pack_backend", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pack = mod.pack

    src = tmp_path / "onedir"
    (src / "ms-playwright" / "chromium-123").mkdir(parents=True)
    (src / "_internal" / "playwright" / "driver").mkdir(parents=True)
    (src / "_internal" / "playwright" / "__init__.py").write_text("", encoding="utf-8")
    (src / "ms-playwright" / "chromium-123" / "chrome").write_bytes(b"big")
    (src / "_internal" / "playwright" / "driver" / "node").write_bytes(b"node")
    (src / "qingci-bot-ce").write_bytes(b"exe")

    out_default = tmp_path / "default.zip"
    files, _ = pack(src, out_default)
    assert files == 2
    with zipfile.ZipFile(out_default) as zf:
        names = set(zf.namelist())
    assert names == {"qingci-bot-ce", "_internal/playwright/__init__.py"}

    out_full = tmp_path / "full.zip"
    files_full, _ = pack(src, out_full, include_browser=True)
    assert files_full == 4
