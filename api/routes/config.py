# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""配置管理接口"""

import asyncio
import logging
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from api.audit import record_audit
from api.auth import require_auth
from bot.config import LLM_PROVIDER_PRESETS, ConfigManager, LLMConfig
from bot.core.bot import get_bot as _get_bot
from bot.core.tasks import spawn_background_task
from bot.llm.manager import LLMManager
from bot.logredact import redact_secrets

logger = logging.getLogger("qingci-bot.api.config")

# 配置锁：惰性创建，避免模块导入时绑定到（可能不同的）事件循环
_config_lock: asyncio.Lock | None = None


def _get_config_lock() -> asyncio.Lock:
    """获取配置锁（在当前事件循环中惰性创建）"""
    global _config_lock
    if _config_lock is None:
        _config_lock = asyncio.Lock()
    return _config_lock


# Bot 未运行时的 ConfigManager 缓存，避免每次请求重复创建/读取文件
_fallback_cfg: ConfigManager | None = None
_fallback_path: Path | None = None


def _get_config_manager() -> ConfigManager:
    """获取 Bot 实例的 ConfigManager，若 Bot 未初始化则使用自定义路径（带缓存）"""
    try:
        bot = _get_bot()
        return bot.config
    except RuntimeError:
        from api.auth import _config_path
        from bot.instances import default_config_path

        global _fallback_cfg, _fallback_path
        path = _config_path or default_config_path()
        if _fallback_cfg is None or path != _fallback_path:
            _fallback_cfg = ConfigManager(path)
            _fallback_cfg.load()
            _fallback_path = path
        return _fallback_cfg


async def _reload_plugin_configs(bot) -> None:
    """将最新全局配置热同步到已加载且声明了 on_config_update 的插件"""
    pm = getattr(bot, "plugin_manager", None)
    if pm is None:
        return
    for plugin in list(getattr(pm, "plugins", {}).values()):
        hook = getattr(plugin, "on_config_update", None)
        if not callable(hook):
            continue
        try:
            if bot.config.get_plugin_config(plugin.name) is not None:
                await pm._load_plugin_config(plugin, bot)
            else:
                plugin.plugin_config = None
                await hook()
        except Exception:
            logger.exception(f"刷新插件 {plugin.name} 配置失败")


async def _apply_runtime_and_plugin_config(bot) -> None:
    """先刷新核心运行期组件（knowledge_store / rate_limiter），再通知插件热更新"""
    reload_runtime = getattr(bot, "reload_runtime_services", None)
    if callable(reload_runtime):
        try:
            await reload_runtime()
        except Exception:
            logger.exception("刷新核心运行期服务失败")
    await _reload_plugin_configs(bot)


def _maybe_notify_bot(reload_llm: bool = True):
    """通知 Bot 配置变更（异步执行，不阻塞 HTTP 响应）

    引用约定：config.reload() 会新建 AppConfig 实例，经 ConfigManager
    属性访问的组件自动取新值；但缓存了子配置对象引用的组件（如
    LLMManager、记忆插件、知识库、限流器）必须在此显式通知刷新。
    """
    try:
        bot = _get_bot()
        if bot:
            bot.config.reload()
            # 运行日志采集开关：配置变更后即时附加/移除日志 Handler（无需重启）
            try:
                from bot.logformat import set_run_log_enabled

                set_run_log_enabled(bot.config.log.run_log_enabled)
            except Exception:
                logger.exception("应用运行日志开关失败")
            if reload_llm and bot.llm:
                # 异步执行 reload，不阻塞 HTTP 请求；保存任务引用并记录异常。
                # config.reload() 会新建 AppConfig，须把新的 session_summary
                # 对象与用量开关一并传入，否则 LLMManager 持有的旧引用不会生效
                spawn_background_task(
                    bot.llm.reload(
                        bot.config.llm,
                        bot.config.session_summary,
                        bot.config.log.usage_tracking,
                    ),
                    name="llm-reload",
                )
            spawn_background_task(
                _apply_runtime_and_plugin_config(bot), name="runtime-and-plugin-config-reload"
            )
    except RuntimeError:
        pass  # Bot 未运行
    except Exception:
        logger.exception("通知 Bot 配置变更失败")


_SENSITIVE_KEYS = {"api_key", "access_token"}
# 敏感字段支持 key 后缀匹配（如 embedding_api_key / aws_secret_access_key），
# 防止同类凭证漏脱敏
_SENSITIVE_SUFFIXES = (
    "api_key",
    "access_token",
    "secret_key",
    "access_key",
    "secret",
    "password",
    "token",
    "credential",
    "auth",
)


def _is_sensitive_key(key: str) -> bool:
    """判断字段名是否为敏感字段（精确匹配或后缀匹配）"""
    if key in _SENSITIVE_KEYS:
        return True
    lower = key.lower()
    return any(lower.endswith(s) for s in _SENSITIVE_SUFFIXES)


def _mask_sensitive(data: dict) -> dict:
    """递归脱敏敏感字段（api_key / access_token / 各类 *api_key / *token 等），返回副本"""
    masked: dict[Any, Any] = {}
    for k, v in data.items():
        if isinstance(v, dict):
            masked[k] = _mask_sensitive(v)
        elif _is_sensitive_key(k) and v:
            masked[k] = "***"
        else:
            masked[k] = v
    return masked


def _filter_masked(data: dict) -> dict:
    """过滤掉脱敏占位符 "***"，保留原值"""
    filtered: dict[Any, Any] = {}
    for k, v in data.items():
        if v == "***":
            continue  # 跳过脱敏占位符
        if isinstance(v, dict):
            filtered[k] = _filter_masked(v)
        elif isinstance(v, list):
            filtered[k] = [_filter_masked(i) if isinstance(i, dict) else i for i in v if i != "***"]
        else:
            filtered[k] = v
    return filtered


def _deep_merge(base: dict, update: dict) -> dict:
    """深度合并 update 到 base"""
    for k, v in update.items():
        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


router = APIRouter()


@router.get("/schema", dependencies=[Depends(require_auth)])
async def get_config_schema():
    """配置 JSON Schema（供 WebUI 按单一来源自动渲染配置表单）

    字段 / 类型 / 默认值 / 描述全部来自 Pydantic 配置模型；
    敏感字段带 ``x-secret`` 标记（前端渲染密码输入框 + 空值保护）。
    """
    from bot.config_schema import build_config_schema

    return build_config_schema()


@router.get("", dependencies=[Depends(require_auth)])
async def get_config():
    """获取完整配置（敏感字段脱敏）"""
    return _mask_sensitive(_get_config_manager().to_dict())


@router.put("", dependencies=[Depends(require_auth)])
async def update_config(data: dict, request: Request):
    """更新配置"""
    async with _get_config_lock():
        try:
            cfg = _get_config_manager()
            current = cfg.to_dict()
            # 过滤脱敏占位符后深度合并
            filtered = _filter_masked(data)
            _deep_merge(current, filtered)
            # 人设历史留痕：用户在 Web UI 把出厂人设「大肥鱼」删空后保存，
            # 打上标记，加载时不再自动补回（见 bot/config.py:apply_default_persona）。
            # 只置位不清零：一旦用户表达过「我配置过人设」，后续空值即真实意图。
            llm_section = current.get("llm")
            if isinstance(llm_section, dict):
                if not llm_section.get("personas") and not llm_section.get("default_persona"):
                    llm_section["persona_configured"] = True
            cfg.update(current)
            _maybe_notify_bot(reload_llm=True)
            # 审计埋点：仅记录变更的顶层字段名，不含字段值（避免泄露密钥）
            await record_audit(
                "config_update", f"更新全局配置，字段: {sorted(filtered.keys())}", request
            )
            return {"message": "配置已更新", "config": _mask_sensitive(cfg.to_dict())}
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except Exception:
            logger.exception("配置更新失败")
            raise HTTPException(status_code=500, detail="内部错误，详见服务端日志") from None


@router.get("/bot", dependencies=[Depends(require_auth)])
async def get_bot_config():
    """获取 Bot 配置（无敏感字段）"""
    return _get_config_manager().bot.model_dump()


@router.put("/bot", dependencies=[Depends(require_auth)])
async def update_bot_config(data: dict, request: Request):
    """更新 Bot 配置（深度合并，未传入字段保留原值）"""
    async with _get_config_lock():
        try:
            cfg = _get_config_manager()
            current = cfg.bot.model_dump()
            _deep_merge(current, {k: v for k, v in data.items() if v is not None})
            full = cfg.to_dict()
            full["bot"] = current
            cfg.update(full)
            _maybe_notify_bot(reload_llm=False)
            # 审计埋点：仅记录变更字段名
            await record_audit(
                "config_update_bot", f"更新 Bot 配置，字段: {sorted(data.keys())}", request
            )
            return {"message": "Bot 配置已更新"}
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except Exception:
            logger.exception("配置更新失败")
            raise HTTPException(status_code=500, detail="内部错误，详见服务端日志") from None


@router.get("/llm", dependencies=[Depends(require_auth)])
async def get_llm_config():
    """获取 LLM 配置（api_key 脱敏）"""
    data = _get_config_manager().llm.model_dump()
    return _mask_sensitive(data)


@router.get("/llm/presets", dependencies=[Depends(require_auth)])
async def get_llm_presets():
    """获取 LLM 提供商预设列表（api_url + 推荐 model）"""
    return {
        "providers": list(LLM_PROVIDER_PRESETS.keys()),
        "presets": LLM_PROVIDER_PRESETS,
    }


@router.put("/llm", dependencies=[Depends(require_auth)])
async def update_llm_config(data: dict, request: Request):
    """更新 LLM 配置（深度合并）"""
    async with _get_config_lock():
        try:
            cfg = _get_config_manager()
            current = cfg.llm.model_dump()
            # 过滤 None 值与脱敏占位 "***"，避免覆盖已有配置
            for k, v in data.items():
                if v is not None and v != "***":
                    current[k] = v
            if current.get("provider") == "custom" and not current.get("api_url"):
                raise HTTPException(
                    status_code=400,
                    detail="custom 提供商必须填写 API 地址（api_url）",
                )
            # 人设历史留痕：用户把出厂人设「大肥鱼」删空并保存后，打上标记，
            # 加载时不再自动补回（见 bot/config.py:apply_default_persona）。
            # 只置位不清零：一旦用户表达过「我配置过人设」，后续空值就是真实意图。
            if not current.get("personas") and not current.get("default_persona"):
                current["persona_configured"] = True
            full = cfg.to_dict()
            full["llm"] = current
            cfg.update(full)
            _maybe_notify_bot(reload_llm=True)
            # 审计埋点：仅记录变更字段名（不含 api_key 等字段值）
            await record_audit(
                "config_update_llm", f"更新 LLM 配置，字段: {sorted(data.keys())}", request
            )
            return {"message": "LLM 配置已更新"}
        except HTTPException:
            raise
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except Exception:
            logger.exception("配置更新失败")
            raise HTTPException(status_code=500, detail="内部错误，详见服务端日志") from None


@router.post("/llm/test", dependencies=[Depends(require_auth)])
async def test_llm_config(data: dict):
    """测试 LLM 连接"""
    manager = None
    try:
        cfg = _get_config_manager()
        current = cfg.llm.model_dump()
        for k, v in _filter_masked(data).items():
            if v is not None:
                current[k] = v

        if current.get("provider") == "custom" and not current.get("api_url"):
            raise HTTPException(
                status_code=400,
                detail="custom 提供商必须填写 API 地址（api_url）",
            )
        manager = LLMManager(LLMConfig(**current))
        available = await manager.check_availability()
        if not available:
            detail = getattr(manager, "last_error", "") or "未知错误"
            # last_error 可能含完整 URL / Key，仅记录日志，不回显客户端
            logger.warning(f"LLM 连接测试失败: {redact_secrets(detail)}")
        return {
            "available": available,
            "message": "LLM 连接正常"
            if available
            else "LLM 连接失败，请检查配置（详见服务端日志）",
        }
    except HTTPException:
        raise
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    except Exception:
        logger.exception("LLM 连接测试失败")
        raise HTTPException(status_code=500, detail="内部错误，详见服务端日志") from None
    finally:
        if manager is not None:
            await manager.close()


@router.post("/llm/models", dependencies=[Depends(require_auth)])
async def list_llm_models(data: dict):
    """查询提供商可用模型列表（按 provider 调用对应模型列表 API）

    请求体与 /llm/test 一致（provider / api_url / api_key / model）。
    支持：
    - OpenAI 兼容（openai/deepseek/siliconflow/custom）: GET {api_url}/models
    - Ollama: GET {base}/api/tags
    - Claude: GET https://api.anthropic.com/v1/models
    - Gemini: GET https://generativelanguage.googleapis.com/v1beta/models
    失败返回 400 并携带具体错误信息，便于前端直接展示。
    """
    import httpx

    cfg = _get_config_manager()
    current = cfg.llm.model_dump()
    for k, v in _filter_masked(data).items():
        if v is not None:
            current[k] = v

    provider = current.get("provider", "")
    api_url = (current.get("api_url") or "").rstrip("/")
    api_key = current.get("api_key") or ""

    async def _fetch(url: str, headers: dict | None = None, params: dict | None = None) -> dict:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(url, headers=headers, params=params)
            resp.raise_for_status()
            return cast(dict, resp.json())

    try:
        if provider == "ollama":
            base = api_url or "http://localhost:11434"
            payload = await _fetch(f"{base}/api/tags")
            models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
        elif provider == "claude":
            base = api_url or "https://api.anthropic.com/v1"
            payload = await _fetch(
                f"{base}/models",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                },
            )
            models = [m.get("id", "") for m in payload.get("data", []) if m.get("id")]
        elif provider == "gemini":
            if not api_key:
                raise ValueError("Gemini 查询模型列表需要填写 API Key")
            payload = await _fetch(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": api_key},
            )
            models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
        else:
            # OpenAI 兼容协议（openai/deepseek/siliconflow/custom）
            if not api_url:
                raise ValueError(f"provider {provider} 需要填写 API 地址（api_url）")
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            payload = await _fetch(f"{api_url}/models", headers=headers)
            models = [m.get("id", "") for m in payload.get("data", []) if m.get("id")]
        return {"models": sorted(set(models))}
    except HTTPException:
        raise
    except Exception as e:
        # 异常消息可能包含完整 URL（如 Gemini key 在 query 中），不回显给客户端
        logger.warning(f"查询模型列表失败: provider={provider}, error={redact_secrets(str(e))}")
        raise HTTPException(
            status_code=400,
            detail="查询模型列表失败，请检查 API 地址与 Key（详见服务端日志）",
        ) from None


@router.get("/onebot", dependencies=[Depends(require_auth)])
async def get_onebot_config():
    """获取 OneBot 连接配置（access_token 脱敏）"""
    data = _get_config_manager().onebot.model_dump()
    return _mask_sensitive(data)


# ============ 配置引导向导 ============


def _is_cross_origin(request: Request) -> bool:
    """浏览器跨源防护：仅允许回环来源完成免鉴权向导

    首次启动窗口期无 API Key，跨源恶意网页可向本机 API 提交向导数据；
    CORS 出于局域网访问需求保持放开，故对免鉴权的向导接口单独校验
    Origin。直接访问 /ui 时 Origin 为回环地址；无 Origin 头（curl 等）
    视为非浏览器请求放行。
    """
    from urllib.parse import urlparse

    origin = request.headers.get("origin", "")
    if not origin:
        return False
    host = (urlparse(origin).hostname or "").lower()
    return host not in ("127.0.0.1", "localhost", "::1")


@router.get("/wizard/status")
async def get_wizard_status():
    """检查是否需要引导配置（免鉴权，首次启动时 config.yaml 可能不存在）"""
    try:
        cfg = _get_config_manager()
    except Exception:
        return {"needs_setup": True, "reason": "config_load_failed"}

    # 已跳过引导则不再提示
    if cfg.bot.wizard_skipped:
        return {"needs_setup": False, "wizard_skipped": True}

    # 判断：api_key 为空 且 未配置任何管理员时，视为未配置
    api_key = cfg.config.api_key or ""
    llm_api_key = cfg.llm.api_key or ""
    super_admin = cfg.bot.super_admin
    admin_users = cfg.bot.admin_users or []

    needs_setup = not api_key and not llm_api_key and not super_admin and not admin_users
    return {
        "needs_setup": needs_setup,
        "config_exists": cfg._path.exists(),
        "has_api_key": bool(api_key),
        "has_llm_key": bool(llm_api_key),
        "has_super_admin": bool(super_admin),
        "has_admin_users": bool(admin_users),
    }


@router.post("/wizard")
async def complete_wizard(request: Request, data: dict):
    """完成初始配置引导（免鉴权，仅首次使用）

    接受字段：
    - 平台：platform（onebot / onebot12 / telegram / qq / feishu / none，默认 onebot）、
      onebot_port / onebot_access_token、onebot12_port / onebot12_access_token、
      telegram_bot_token、qq_app_id / qq_app_secret / qq_sandbox、
      feishu_app_id / feishu_app_secret / feishu_domain
    - 管理员：admin_qq（超级管理员 ID，平台无关字符串）
    - LLM：skip_llm（可选，true 跳过 LLM 配置）、provider、api_key、api_url、model

    安全约束：仅当配置尚未完成（api_key 与 admin_users 均为空）时允许调用，
    防止已配置后被未授权方篡改 LLM/管理员/平台配置；同时拒绝浏览器跨源请求。
    """
    if _is_cross_origin(request):
        raise HTTPException(status_code=403, detail="禁止跨源完成配置向导") from None
    async with _get_config_lock():
        try:
            cfg = _get_config_manager()
            current = cfg.to_dict()
            configured_key = (cfg.config.api_key or "").strip()
            configured_super = cfg.bot.super_admin
            configured_admins = cfg.bot.admin_users or []
            if configured_key or configured_super or configured_admins:
                raise HTTPException(
                    status_code=403,
                    detail="配置已完成，向导仅限首次使用",
                )

            # 1. 接入平台配置（默认 onebot 兼容旧调用方）
            platform = str(data.get("platform", "") or "onebot").strip().lower()
            valid_platforms = {"onebot", "onebot12", "telegram", "qq", "feishu", "none"}
            if platform not in valid_platforms:
                raise HTTPException(status_code=400, detail=f"不支持的平台类型：{platform}")

            platforms_cfg = current.setdefault("platforms", {})
            ob12_cfg = platforms_cfg.setdefault("onebot12", {})
            tg_cfg = platforms_cfg.setdefault("telegram", {})
            qq_cfg = platforms_cfg.setdefault("qq", {})
            feishu_cfg = platforms_cfg.setdefault("feishu", {})

            def _parse_port(raw: Any, label: str) -> int | None:
                if raw is None or str(raw).strip() == "":
                    return None
                try:
                    p = int(str(raw).strip())
                except (ValueError, TypeError):
                    raise HTTPException(
                        status_code=400, detail=f"{label}端口无效（需为 1024-65535 的整数）"
                    ) from None
                if not (1024 <= p <= 65535):
                    raise HTTPException(
                        status_code=400, detail=f"{label}端口超出范围（需为 1024-65535）"
                    )
                return p

            if platform == "onebot":
                current["onebot"]["enabled"] = True
                ob12_cfg["enabled"] = False
                tg_cfg["enabled"] = False
                qq_cfg["enabled"] = False
                feishu_cfg["enabled"] = False
                port = _parse_port(data.get("onebot_port"), "OneBot 11")
                if port is not None:
                    current["onebot"]["port"] = port
                ob_token = str(data.get("onebot_access_token", "") or "").strip()
                if ob_token:
                    current["onebot"]["access_token"] = ob_token
            elif platform == "onebot12":
                current["onebot"]["enabled"] = False
                ob12_cfg["enabled"] = True
                tg_cfg["enabled"] = False
                qq_cfg["enabled"] = False
                feishu_cfg["enabled"] = False
                port = _parse_port(data.get("onebot12_port"), "OneBot 12")
                if port is not None:
                    ob12_cfg["port"] = port
                ob12_token = str(data.get("onebot12_access_token", "") or "").strip()
                if ob12_token:
                    ob12_cfg["access_token"] = ob12_token
            elif platform == "telegram":
                tg_token = str(data.get("telegram_bot_token", "") or "").strip()
                if not tg_token:
                    raise HTTPException(status_code=400, detail="Telegram Bot Token 不能为空")
                current["onebot"]["enabled"] = False
                ob12_cfg["enabled"] = False
                tg_cfg["enabled"] = True
                tg_cfg["token"] = tg_token
                qq_cfg["enabled"] = False
                feishu_cfg["enabled"] = False
            elif platform == "qq":
                qq_app_id = str(data.get("qq_app_id", "") or "").strip()
                qq_app_secret = str(data.get("qq_app_secret", "") or "").strip()
                if not qq_app_id or not qq_app_secret:
                    raise HTTPException(
                        status_code=400, detail="QQ 官方机器人需填写 AppID 与 AppSecret"
                    )
                current["onebot"]["enabled"] = False
                ob12_cfg["enabled"] = False
                tg_cfg["enabled"] = False
                qq_cfg["enabled"] = True
                qq_cfg["app_id"] = qq_app_id
                qq_cfg["app_secret"] = qq_app_secret
                qq_cfg["sandbox"] = bool(data.get("qq_sandbox", False))
                feishu_cfg["enabled"] = False
            elif platform == "feishu":
                fs_app_id = str(data.get("feishu_app_id", "") or "").strip()
                fs_app_secret = str(data.get("feishu_app_secret", "") or "").strip()
                if not fs_app_id or not fs_app_secret:
                    raise HTTPException(
                        status_code=400, detail="飞书 / Lark 机器人需填写 App ID 与 App Secret"
                    )
                fs_domain = str(data.get("feishu_domain", "feishu") or "feishu").strip().lower()
                if fs_domain not in ("feishu", "lark"):
                    raise HTTPException(status_code=400, detail="飞书服务区域仅支持 feishu 或 lark")
                current["onebot"]["enabled"] = False
                ob12_cfg["enabled"] = False
                tg_cfg["enabled"] = False
                qq_cfg["enabled"] = False
                feishu_cfg["enabled"] = True
                feishu_cfg["app_id"] = fs_app_id
                feishu_cfg["app_secret"] = fs_app_secret
                feishu_cfg["domain"] = fs_domain
            # platform == "none"：保留默认禁用/现状，由用户稍后在设置页自行启用

            # 2. LLM 配置（支持 skip_llm 跳过；Ollama 免 API Key；保留自定义 api_url/model）
            skip_llm = bool(data.get("skip_llm", False))
            provider = str(data.get("provider", "") or "deepseek").strip()
            final_model = current.get("llm", {}).get("model", "")
            if not skip_llm:
                api_key = str(data.get("api_key", "") or "").strip()
                custom_url = str(data.get("api_url", "") or "").strip()
                custom_model = str(data.get("model", "") or "").strip()

                if provider != "ollama" and not api_key:
                    raise HTTPException(status_code=400, detail="API Key 不能为空")
                if provider == "custom" and not custom_url:
                    raise HTTPException(status_code=400, detail="自定义提供商需填写 API 地址")

                preset = LLM_PROVIDER_PRESETS.get(provider, LLM_PROVIDER_PRESETS["deepseek"])
                current["llm"]["provider"] = provider
                current["llm"]["api_key"] = api_key
                current["llm"]["api_url"] = custom_url or preset["api_url"]
                final_model = custom_model or preset["model"]
                current["llm"]["model"] = final_model

            # 3. 超级管理员 ID（唯一，拥有全部权限；平台无关字符串标识）
            admin_qq = data.get("admin_qq")
            if admin_qq is not None:
                admin_id = str(admin_qq).strip()
                if admin_id:
                    current["bot"]["super_admin"] = admin_id

            # 标记已完成首次引导：即使选择了 Ollama（无 api_key）或跳过 LLM 且未填管理员，
            # 也不会在跳转首页后再次被路由守卫拦回 /setup
            current["bot"]["wizard_skipped"] = True

            cfg.update(current)
            # 同步更新当前实例的 instance.json 主平台标记，避免实例管理页与侧边栏仍显示默认 OneBot 11
            if platform != "none":
                from bot.instances import update_instance_platform

                update_instance_platform(cfg._path.parent, platform)
            _maybe_notify_bot(reload_llm=not skip_llm)

            return {
                "message": "初始配置完成",
                "platform": platform,
                "provider": "" if skip_llm else provider,
                "model": "" if skip_llm else final_model,
                "restart_required": platform not in ("onebot", "none"),
            }
        except HTTPException:
            raise
        except Exception:
            logger.exception("初始配置向导失败")
            raise HTTPException(status_code=500, detail="内部错误，详见服务端日志") from None


@router.post("/wizard/skip")
async def skip_wizard(request: Request):
    """跳过首次配置引导（免鉴权，仅未配置完成时可跳过）"""
    if _is_cross_origin(request):
        raise HTTPException(status_code=403, detail="禁止跨源跳过配置向导") from None
    async with _get_config_lock():
        try:
            cfg = _get_config_manager()
            configured_key = (cfg.config.api_key or "").strip()
            configured_super = cfg.bot.super_admin
            configured_admins = cfg.bot.admin_users or []
            if configured_key or configured_super or configured_admins:
                raise HTTPException(status_code=403, detail="配置已完成，无需跳过引导")
            current = cfg.to_dict()
            current["bot"]["wizard_skipped"] = True
            cfg.update(current)
            return {"message": "已跳过配置引导"}
        except HTTPException:
            raise
        except Exception:
            logger.exception("跳过配置引导失败")
            raise HTTPException(status_code=500, detail="内部错误，详见服务端日志") from None
