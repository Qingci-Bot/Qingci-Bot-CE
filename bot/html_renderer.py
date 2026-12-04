# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""HTML → 图片渲染服务（可选能力）

基于 Playwright 无头 Chromium 将 HTML 渲染为 JPEG/PNG 图片，供签到卡等
需要「HTML 模板 → 图片消息」的插件复用。

设计要点：
- playwright 为可选依赖（`pyproject.toml` 的 `[render]` 分组）。未安装、
  浏览器未下载或 `render.enabled` 关闭时渲染能力不可用：`render_html()`
  抛出 `HtmlRenderUnavailableError`，调用方应回退（如纯文本签到），
  框架启动不受影响。
- 浏览器实例惰性创建并复用（进程内单例），空闲超过 `render.idle_timeout`
  （默认 300 秒）后自动关闭释放内存，Bot 停止时经 `close()` 兜底关闭；
  `close()` 幂等，从未使用过渲染器时为零开销。
- 能力探测 `probe()` 实际启动一次浏览器验证可用性并缓存结果，验证后若无
  活跃渲染立即关闭浏览器（避免启动即常驻吃内存），供 `GET /api/bot/status`
  的 `render` 字段与插件侧 `bot.html_renderer` 查询；探测失败仅记日志，
  不阻断启动。
- 渲染统一 `wait_until="load"` 并注入禁用 CSS 动画/过渡的样式（与 T2I
  服务 `animations: disabled` 语义对齐）；截图范围即 viewport 区域，
  `device_scale_factor` 控制输出清晰度。
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx

from .errors import HtmlRenderError  # noqa: F401  # 错误基类唯一定义在 bot/errors.py，此处 re-export 兼容既有导入

if TYPE_CHECKING:
    from .config import RenderConfig

logger = logging.getLogger("qingci-bot.core.html_renderer")

# 无头浏览器常用参数：--no-sandbox 兼容 Docker/root 环境，
# --disable-dev-shm-usage 规避容器 /dev/shm 过小导致的崩溃（Windows 上均无害）。
#
# 信任边界：--no-sandbox 意味着页面内嵌 JS 在无沙箱 Chromium 中执行，
# 可发起出站请求/读取本机资源。渲染内容来自已加载插件的 HTML 模板
# （插件属受信代码）；第三方模板源请视为高风险配置。勿对来源不可信
# 的 HTML 调用本渲染服务。
_BROWSER_ARGS = ["--no-sandbox", "--disable-dev-shm-usage"]

# 注入页面以禁用动画/过渡，保证渲染结果稳定可复现
_ANIMATION_DISABLE_STYLE = """
<style>
* { animation: none !important; transition: none !important; }
</style>
"""

# 输出文件临时文件前缀
_TEMP_FILE_PREFIX = "qingci-render-"


class HtmlRenderUnavailableError(HtmlRenderError):
    """渲染能力不可用（playwright 未安装 / 浏览器缺失 / render.enabled 关闭）"""

    code = "html_render_unavailable"


class HtmlRenderTimeoutError(HtmlRenderError):
    """渲染超时"""

    code = "html_render_timeout"


def _import_async_playwright() -> Any:
    """惰性导入 playwright.async_api.async_playwright（可选依赖，未安装返回 None）"""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return None
    return async_playwright


def _external_render_endpoint() -> tuple[str, str] | None:
    """读取外部 HTML 渲染桥接配置（如 Electron 桌面壳提供的本地渲染服务）。

    返回 ``(url, token)`` 或 ``None``；必须同时配置 URL 与 Token 才启用。
    """
    url = os.environ.get("QINGCI_HTML_RENDER_URL", "").strip()
    token = os.environ.get("QINGCI_HTML_RENDER_TOKEN", "").strip()
    if url and token:
        return url, token
    return None


class HtmlRenderer:
    """HTML → 图片渲染服务（进程内单例，惰性启动浏览器）

    线程模型：浏览器/页面操作均为 asyncio 协程，事件循环内串行使用；
    并发渲染由调用方自行限流（本项目事件处理已受并发信号量约束）。
    """

    def __init__(self, config: RenderConfig):
        self._config = config
        self._playwright: Any = None
        self._browser: Any = None
        self._probe: dict[str, Any] | None = None
        self._probe_lock = asyncio.Lock()
        # 浏览器生命周期互斥：防止 _ensure_browser 双启动 / 句柄覆盖 / close 互踩
        # （独立于 _probe_lock；probe 内部会调用 _ensure_browser，二者职责不同）
        self._browser_lock = asyncio.Lock()
        self._idle_task: asyncio.Task[None] | None = None
        self._active_renders: int = 0

    # ============ 配置 / 状态 ============

    @property
    def config(self) -> RenderConfig:
        return self._config

    def is_supported(self) -> bool:
        """是否存在可用的渲染后端（外部桌面桥接或本地 playwright 包；快检，不启动浏览器）"""
        return _external_render_endpoint() is not None or _import_async_playwright() is not None

    def status_info(self) -> dict[str, Any]:
        """同步状态快照（供 /api/bot/status 与插件查询）"""
        info: dict[str, Any] = {
            "enabled": bool(self._config.enabled),
            "supported": self.is_supported(),
            "available": False,
            "reason": "",
            "checked": False,
        }
        if self._probe is not None:
            info["available"] = bool(self._probe.get("available"))
            info["reason"] = str(self._probe.get("reason") or "")
            info["checked"] = True
        return info

    async def probe(self) -> dict[str, Any]:
        """实际探测渲染能力（优先外部桌面桥接，否则启动一次浏览器验证），结果缓存供状态查询"""
        async with self._probe_lock:
            if self._probe is not None:
                return dict(self._probe)
            playwright_installed = _import_async_playwright() is not None
            result: dict[str, Any] = {
                "playwright_installed": playwright_installed,
                "available": False,
                "reason": "",
                "checked": True,
            }
            external = _external_render_endpoint()
            if external is not None:
                if await self._probe_external(*external):
                    result["available"] = True
                    self._probe = result
                    return dict(result)
                logger.warning("外部 HTML 渲染桥接探测失败，尝试回退本地 Playwright")

            if not playwright_installed:
                result["reason"] = (
                    "playwright 未安装，可用 `uv pip install 'qingci-bot-ce[render]'` "
                    "与 `playwright install chromium` 启用 HTML 渲染"
                )
            else:
                was_running = self._browser is not None
                try:
                    await self._ensure_browser()
                    result["available"] = True
                except Exception as exc:
                    result["reason"] = f"{type(exc).__name__}: {exc}"
                    logger.warning(f"HTML 渲染能力探测失败: {result['reason']}")
                else:
                    # 仅由 probe 临时拉起且当前无活跃渲染时，立即释放浏览器，
                    # 避免启动阶段就把 Chromium 常驻在内存里
                    if not was_running and self._active_renders == 0:
                        await self.close()
            self._probe = result
            return dict(result)

    # ============ 渲染 ============

    async def render_html(
        self,
        html: str,
        output_path: str | Path | None = None,
        *,
        width: int | None = None,
        height: int | None = None,
        image_format: str | None = None,
        quality: int | None = None,
        device_scale_factor: float | None = None,
        timeout: float | None = None,
        full_page: bool = False,
    ) -> Path:
        """渲染 HTML 为图片并写入文件，返回文件路径

        - 输出格式由 image_format 决定（jpeg / png，默认取配置 render.format）
        - output_path 省略时写入临时文件（调用方负责清理）
        - 能力不可用时抛出 HtmlRenderUnavailableError，调用方应回退
        """
        if not self._config.enabled:
            raise HtmlRenderUnavailableError("render.enabled 已关闭，HTML 渲染不可用")
        fmt = (image_format or self._config.format or "jpeg").lower()
        if fmt not in ("jpeg", "png"):
            raise ValueError(f"不支持的图片格式: {fmt}")
        width = width or self._config.default_width
        height = height or self._config.default_height
        quality = quality if quality is not None else self._config.quality
        scale = (
            device_scale_factor
            if device_scale_factor is not None
            else self._config.device_scale_factor
        )
        timeout = timeout if timeout is not None else self._config.timeout
        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")

        external = _external_render_endpoint()
        if external is not None:
            return await self._render_via_external(
                *external,
                html=html,
                output_path=output_path,
                fmt=fmt,
                width=width,
                height=height,
                quality=quality,
                scale=scale,
                timeout=timeout,
                full_page=full_page,
            )

        self._cancel_idle_timer()
        self._active_renders += 1
        try:
            browser = await self._ensure_browser()
            return await asyncio.wait_for(
                self._render_once(
                    browser,
                    html,
                    output_path=output_path,
                    fmt=fmt,
                    width=width,
                    height=height,
                    quality=quality,
                    scale=scale,
                    full_page=full_page,
                ),
                timeout=timeout,
            )
        except TimeoutError:
            # 超时取消可能让浏览器处于不稳定状态，关闭后下次自动重建
            logger.warning(f"HTML 渲染超时（>{timeout}s），将重建浏览器实例")
            await self.close()
            raise HtmlRenderTimeoutError(f"HTML 渲染超时（>{timeout}s）") from None
        except HtmlRenderError:
            raise
        except Exception as exc:
            logger.exception("HTML 渲染失败")
            await self.close()
            raise HtmlRenderError(f"HTML 渲染失败: {type(exc).__name__}: {exc}") from exc
        finally:
            self._active_renders -= 1
            if self._active_renders == 0 and self._browser is not None:
                self._schedule_idle_close()

    async def close(self) -> None:
        """关闭浏览器与 playwright 句柄（幂等；未使用过渲染器时零开销）"""
        self._cancel_idle_timer()
        async with self._browser_lock:
            if self._browser is not None:
                try:
                    await self._browser.close()
                except Exception:
                    logger.debug("关闭渲染浏览器失败（忽略）", exc_info=True)
                self._browser = None
            if self._playwright is not None:
                try:
                    await self._playwright.stop()
                except Exception:
                    logger.debug("停止 playwright 失败（忽略）", exc_info=True)
                self._playwright = None

    # ============ 内部实现 ============

    @staticmethod
    async def _probe_external(url: str, token: str) -> bool:
        """探测外部桌面渲染服务是否就绪"""
        health_url = url.removesuffix("/render") + "/health"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(
                    health_url,
                    headers={"Authorization": f"Bearer {token}"},
                )
            return resp.status_code == 200
        except Exception:
            logger.debug("外部 HTML 渲染服务健康检查失败", exc_info=True)
            return False

    async def _render_via_external(
        self,
        url: str,
        token: str,
        *,
        html: str,
        output_path: str | Path | None,
        fmt: str,
        width: int,
        height: int,
        quality: int,
        scale: float,
        timeout: float,
        full_page: bool = False,
    ) -> Path:
        """通过外部本地渲染桥接（如 Electron 内置 Chromium）将 HTML 渲染为图片"""
        payload = {
            "html": html,
            "width": width,
            "height": height,
            "format": fmt,
            "quality": quality,
            "device_scale_factor": scale,
            "timeout": timeout,
            "full_page": full_page,
        }
        try:
            async with httpx.AsyncClient(timeout=timeout + 2.0) as client:
                resp = await client.post(
                    url,
                    json=payload,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.TimeoutException:
            raise HtmlRenderTimeoutError(f"HTML 渲染超时（>{timeout}s）") from None
        except Exception as exc:
            logger.exception("外部 HTML 渲染请求失败")
            raise HtmlRenderError(f"HTML 渲染失败: {type(exc).__name__}: {exc}") from exc

        if resp.status_code == 504:
            raise HtmlRenderTimeoutError(f"HTML 渲染超时（>{timeout}s）")
        if resp.status_code != 200:
            detail = resp.text[:300]
            raise HtmlRenderError(f"HTML 渲染失败（HTTP {resp.status_code}）: {detail}")
        return self._write_output(resp.content, output_path, fmt)

    def _cancel_idle_timer(self) -> None:
        """取消待执行的空闲关闭定时器（避免在自身协程内自取消）"""
        task = self._idle_task
        self._idle_task = None
        if task is None or task.done():
            return
        try:
            cur = asyncio.current_task()
        except RuntimeError:
            cur = None
        if task is not cur:
            task.cancel()

    def _schedule_idle_close(self) -> None:
        """渲染结束后启动空闲自动关闭定时器"""
        self._cancel_idle_timer()
        idle_timeout = self._config.idle_timeout
        if idle_timeout <= 0 or self._browser is None:
            return
        self._idle_task = asyncio.create_task(self._idle_close_worker(idle_timeout))

    async def _idle_close_worker(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            if self._active_renders == 0 and self._browser is not None:
                logger.debug(f"HTML 渲染浏览器空闲超过 {delay}s，自动关闭释放内存")
                await self.close()
        except asyncio.CancelledError:
            return

    async def _ensure_browser(self) -> Any:
        """惰性启动并复用无头浏览器（_browser_lock 保证进程内单实例）"""
        async with self._browser_lock:
            if self._browser is not None:
                return self._browser
            async_playwright = _import_async_playwright()
            if async_playwright is None:
                raise HtmlRenderUnavailableError(
                    "playwright 未安装，可用 `uv pip install 'qingci-bot-ce[render]'` "
                    "与 `playwright install chromium` 启用 HTML 渲染"
                )
            self._playwright = await async_playwright().start()
            try:
                self._browser = await self._playwright.chromium.launch(args=_BROWSER_ARGS)
            except Exception:
                # 启动失败时清理已启动的 playwright 句柄，避免资源泄漏
                try:
                    await self._playwright.stop()
                except Exception:
                    pass
                self._playwright = None
                raise
            return self._browser

    async def _render_once(
        self,
        browser: Any,
        html: str,
        *,
        output_path: str | Path | None,
        fmt: str,
        width: int,
        height: int,
        quality: int,
        scale: float,
        full_page: bool = False,
    ) -> Path:
        """在指定浏览器上完成一次渲染（页面生命周期在此方法内闭环）"""
        page = await browser.new_page(
            viewport={"width": width, "height": height},
            device_scale_factor=scale,
        )
        try:
            await page.set_content(html + _ANIMATION_DISABLE_STYLE, wait_until="load")
            kwargs: dict[str, Any] = {
                "type": fmt,
                "full_page": full_page,
            }
            if not full_page:
                kwargs["clip"] = {"x": 0, "y": 0, "width": width, "height": height}
            if fmt == "jpeg":
                kwargs["quality"] = quality
            data = await page.screenshot(**kwargs)
        finally:
            try:
                await page.close()
            except Exception:
                pass
        return self._write_output(cast(bytes, data), output_path, fmt)

    @staticmethod
    def _write_output(data: bytes, output_path: str | Path | None, fmt: str) -> Path:
        """写入渲染产物：指定路径（自动建目录）或临时文件"""
        if output_path is None:
            suffix = ".jpg" if fmt == "jpeg" else ".png"
            fd, tmp = tempfile.mkstemp(suffix=suffix, prefix=_TEMP_FILE_PREFIX)
            os.close(fd)
            path = Path(tmp)
        else:
            path = Path(output_path)
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path
