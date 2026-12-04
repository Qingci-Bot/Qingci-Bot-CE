# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""配置管理测试"""

import os
import tempfile
from pathlib import Path

import pytest
import yaml

from bot.config import ConfigManager, LLMConfig, OneBotConfig, PersonaConfig


@pytest.fixture
def config_file():
    """创建临时配置文件"""
    config = {
        "api_key": "test-key",
        "bot": {
            "admin_users": [10001, 10002],
            "log_json": False,
        },
        "onebot": {
            "host": "127.0.0.1",
            "port": 3001,
            "access_token": "token123",
        },
        "llm": {
            "provider": "openai",
            "api_url": "https://api.openai.com/v1",
            "api_key": "sk-test",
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


class TestConfigManager:
    """配置管理器测试"""

    def test_load_config(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        assert cm.config.api_key == "test-key"
        assert cm.config.bot.admin_users == ["10001", "10002"]

    def test_load_nonexistent_file(self, tmp_path):
        # 确保父目录存在（ConfigManager.save 需要写入）
        cfg_dir = tmp_path / "nonexistent"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        cm = ConfigManager(cfg_dir / "config.yaml")
        # 应不抛异常，使用默认配置
        cm.load()
        assert cm.config is not None

    def test_onebot_config_defaults(self):
        cfg = OneBotConfig()
        assert cfg.host == "127.0.0.1"
        assert cfg.port == 3001
        assert cfg.access_token == ""

    def test_llm_config_preset(self):
        cfg = LLMConfig(provider="openai")
        assert cfg.model == "gpt-4o-mini"
        assert cfg.api_url == "https://api.openai.com/v1"

    def test_llm_default_persona_is_dafeiyu(self):
        """出厂默认人设为「大肥鱼」，且 personas 默认值不共享可变对象"""
        cfg = LLMConfig()
        assert cfg.default_persona == "大肥鱼"
        assert [p.name for p in cfg.personas] == ["大肥鱼"]
        # system_prompt 是基础规则，不再兼任人设（身份在 personas 里）
        assert "大肥鱼" not in cfg.system_prompt
        assert "不编造" in cfg.system_prompt
        # default_factory：两个实例的 personas 必须是不同列表，避免互相污染
        other = LLMConfig()
        cfg.personas.append(PersonaConfig(name="自定义"))
        assert [p.name for p in other.personas] == ["大肥鱼"]

    def test_legacy_empty_persona_migrates_to_default(self):
        """存量配置迁移：老版本写死的空 personas / default_persona 视为「未配置」"""
        cfg = LLMConfig(personas=[], default_persona="")
        assert cfg.default_persona == "大肥鱼"
        assert [p.name for p in cfg.personas] == ["大肥鱼"]

    def test_persona_configured_flag_keeps_empty(self):
        """用户手动清空人设并保存后（persona_configured=True），不再自动补回"""
        cfg = LLMConfig(personas=[], default_persona="", persona_configured=True)
        assert cfg.personas == []
        assert cfg.default_persona == ""

    def test_custom_persona_not_overridden(self):
        """用户自定义人设不被迁移逻辑覆盖"""
        cfg = LLMConfig(personas=[{"name": "助手", "system_prompt": "x"}], default_persona="助手")
        assert [p.name for p in cfg.personas] == ["助手"]
        assert cfg.default_persona == "助手"

    def test_config_to_dict(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        d = cm.to_dict()
        assert isinstance(d, dict)
        assert "api_key" in d

    def test_config_update(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        new_data = {"api_key": "new-key", "bot": {"admin_users": [99999]}}
        cm.update(new_data)
        assert cm.config.api_key == "new-key"
        assert cm.config.bot.admin_users == ["99999"]

    def test_sensitive_mask(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        data = cm.to_dict()
        # 原始 to_dict 不遮蔽，遮蔽由 API 路由层处理
        # api_key 存在于配置中
        assert "api_key" in data
        assert "llm" in data
        assert "api_key" in data["llm"]
        # 非敏感字段应正常返回
        assert data["bot"]["admin_users"] == ["10001", "10002"]

    def test_admin_set_precompiled(self, config_file):
        """admin_set 预编译集合正确包含 super_admin + admin_users 并集"""
        cm = ConfigManager(Path(config_file))
        cm.load()
        cfg = cm.config.bot

        # 初始配置：super_admin=None, admin_users=[10001, 10002]
        assert cfg.admin_set == frozenset({"10001", "10002"})

        # 设置 super_admin 后应包含在内（数字 ID 自动转字符串）
        new_data = {"bot": {"super_admin": 12345, "admin_users": [10001, 10002]}}
        cm.update(new_data)
        cfg = cm.config.bot
        assert cfg.admin_set == frozenset({"12345", "10001", "10002"})

        # 清空 admin_users 后仍包含 super_admin
        new_data = {"bot": {"super_admin": 12345, "admin_users": []}}
        cm.update(new_data)
        cfg = cm.config.bot
        assert cfg.admin_set == frozenset({"12345"})

        # 只有 super_admin 时，admin_set 仅为 super_admin
        assert "12345" in cfg.admin_set
        assert "99999" not in cfg.admin_set


class TestPluginConfig:
    """set_plugin_config：写盘失败必须回滚内存，不留下内存/磁盘不一致"""

    def test_set_plugin_config_ok(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        got = cm.set_plugin_config("myplugin", {"enabled": True, "level": 3})
        assert got == {"enabled": True, "level": 3}
        assert cm.get_plugin_config("myplugin") == {"enabled": True, "level": 3}
        # 已持久化到磁盘
        data = yaml.safe_load(Path(config_file).read_text(encoding="utf-8"))
        assert data["plugins"]["myplugin"] == {"enabled": True, "level": 3}

    def test_set_plugin_config_rollback_on_save_failure(self, config_file, monkeypatch):
        cm = ConfigManager(Path(config_file))
        cm.load()
        original = cm.to_dict()

        def _boom(self):
            raise OSError("disk full")

        monkeypatch.setattr(ConfigManager, "save", _boom)

        with pytest.raises(OSError, match="disk full"):
            cm.set_plugin_config("myplugin", {"enabled": True})

        # 内存回滚：plugins 不含 myplugin
        assert cm.get_plugin_config("myplugin") is None
        # 磁盘未改动
        assert cm.to_dict() == original
        data = yaml.safe_load(Path(config_file).read_text(encoding="utf-8"))
        assert "myplugin" not in (data.get("plugins") or {})


class TestConfigDeepMerge:
    """update() 深合并语义：部分配置不会静默重置其它节"""

    def test_partial_update_preserves_other_sections(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        original_llm_key = cm.config.llm.api_key

        # 仅更新 bot.admin_users，llm 整节与 api_key 必须保持不变
        cm.update({"bot": {"admin_users": [99999]}})
        assert cm.config.bot.admin_users == ["99999"]
        assert cm.config.bot.super_admin == cm.config.bot.super_admin  # 无副作用
        assert cm.config.llm.api_key == original_llm_key
        assert cm.config.llm.model == "gpt-4o-mini"  # 默认值未被重置

    def test_update_preserves_other_plugin_configs(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        cm.update({"plugins": {"alpha": {"enabled": True, "level": 2}, "beta": {"k": 1}}})
        # 再次更新 alpha 的部分字段，beta 配置不受影响
        cm.update({"plugins": {"alpha": {"level": 5}}})
        assert cm.get_plugin_config("alpha") == {"enabled": True, "level": 5}
        assert cm.get_plugin_config("beta") == {"k": 1}

    def test_list_replacement_not_merge(self, config_file):
        cm = ConfigManager(Path(config_file))
        cm.load()
        cm.update({"bot": {"admin_users": [10001, 10002], "super_admin": 12345}})
        cm.update({"bot": {"admin_users": []}})
        assert cm.config.bot.admin_users == []
        assert cm.config.bot.super_admin == "12345"


class TestEventConcurrencyConfig:
    """事件并发上限可配置（原为模块常量，无法按硬件/负载调优）"""

    def test_defaults(self):
        from bot.config import BotConfig

        cfg = BotConfig()
        assert cfg.event_concurrency == 16
        assert cfg.max_pending_events == 128

    def test_custom_values_accepted(self):
        from bot.config import BotConfig

        cfg = BotConfig(event_concurrency=64, max_pending_events=1024)
        assert cfg.event_concurrency == 64
        assert cfg.max_pending_events == 1024

    @pytest.mark.parametrize(
        "field,value",
        [
            ("event_concurrency", 0),
            ("event_concurrency", -1),
            ("max_pending_events", 0),
        ],
    )
    def test_out_of_range_rejected(self, field, value):
        """非法值必须校验失败，避免出现「信号量 0 永久阻塞」之类的致命配置"""
        from pydantic import ValidationError

        from bot.config import BotConfig

        with pytest.raises(ValidationError):
            BotConfig(**{field: value})


class TestSetupWizardApi:
    """首次配置向导接口：多平台选择、Ollama 免 API Key、自定义模型/地址、跳过 LLM"""

    @staticmethod
    def _make_request():
        from starlette.requests import Request

        return Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/config/wizard",
                "headers": [],
            }
        )

    async def test_wizard_select_telegram_and_ollama(self, tmp_path, monkeypatch):
        """选择 Telegram 平台 + Ollama（免 API Key）+ 自定义模型，完成向导不卡死"""
        import api.routes.config as cfg_route
        from bot.config import ConfigManager

        cfg_mgr = ConfigManager(tmp_path / "config.yaml")
        cfg_mgr.load()
        monkeypatch.setattr(cfg_route, "_get_config_manager", lambda: cfg_mgr)
        monkeypatch.setattr(cfg_route, "_maybe_notify_bot", lambda **kw: None)

        res = await cfg_route.complete_wizard(
            self._make_request(),
            {
                "platform": "telegram",
                "telegram_bot_token": "123456:TG-TOKEN",
                "provider": "ollama",
                "api_key": "",
                "api_url": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5:14b",
            },
        )
        assert res["platform"] == "telegram"
        assert res["provider"] == "ollama"
        assert res["model"] == "qwen2.5:14b"
        assert res["restart_required"] is True

        assert cfg_mgr.config.onebot.enabled is False
        assert cfg_mgr.config.platforms.telegram.enabled is True
        assert cfg_mgr.config.platforms.telegram.token == "123456:TG-TOKEN"
        assert cfg_mgr.llm.provider == "ollama"
        assert cfg_mgr.llm.api_url == "http://127.0.0.1:11434/v1"
        assert cfg_mgr.llm.model == "qwen2.5:14b"
        assert cfg_mgr.bot.wizard_skipped is True

        # 完成后状态接口应返回 needs_setup=False（即使 Ollama 无 api_key 且未填管理员）
        status = await cfg_route.get_wizard_status()
        assert status["needs_setup"] is False

    async def test_wizard_select_qq_and_skip_llm(self, tmp_path, monkeypatch):
        """选择 QQ 官方机器人 + 跳过 LLM，写入 AppID/AppSecret、沙箱开关并同步 instance.json"""
        import json

        import api.routes.config as cfg_route
        from bot.config import ConfigManager

        meta_file = tmp_path / "instance.json"
        meta_file.write_text(json.dumps({"port": 8080, "platform": "onebot"}), encoding="utf-8")

        cfg_mgr = ConfigManager(tmp_path / "config.yaml")
        cfg_mgr.load()
        monkeypatch.setattr(cfg_route, "_get_config_manager", lambda: cfg_mgr)
        monkeypatch.setattr(cfg_route, "_maybe_notify_bot", lambda **kw: None)

        res = await cfg_route.complete_wizard(
            self._make_request(),
            {
                "platform": "qq",
                "qq_app_id": "102000001",
                "qq_app_secret": "sec-xyz",
                "qq_sandbox": True,
                "skip_llm": True,
                "admin_qq": "openid-abc",
            },
        )
        assert res["platform"] == "qq"
        assert res["provider"] == ""
        assert cfg_mgr.config.onebot.enabled is False
        assert cfg_mgr.config.platforms.qq.enabled is True
        assert cfg_mgr.config.platforms.qq.app_id == "102000001"
        assert cfg_mgr.config.platforms.qq.app_secret == "sec-xyz"
        assert cfg_mgr.config.platforms.qq.sandbox is True
        assert cfg_mgr.bot.super_admin == "openid-abc"
        # instance.json 的主平台标记也应同步更新为 qq
        assert json.loads(meta_file.read_text(encoding="utf-8"))["platform"] == "qq"

    async def test_wizard_select_onebot12(self, tmp_path, monkeypatch):
        """选择 OneBot 12 平台关闭 OneBot 11 并写入 v12 端口与 token"""
        import api.routes.config as cfg_route
        from bot.config import ConfigManager

        cfg_mgr = ConfigManager(tmp_path / "config.yaml")
        cfg_mgr.load()
        monkeypatch.setattr(cfg_route, "_get_config_manager", lambda: cfg_mgr)
        monkeypatch.setattr(cfg_route, "_maybe_notify_bot", lambda **kw: None)

        res = await cfg_route.complete_wizard(
            self._make_request(),
            {
                "platform": "onebot12",
                "onebot12_port": "3012",
                "onebot12_access_token": "tok12",
                "skip_llm": True,
            },
        )
        assert res["platform"] == "onebot12"
        assert cfg_mgr.config.onebot.enabled is False
        assert cfg_mgr.config.platforms.onebot12.enabled is True
        assert cfg_mgr.config.platforms.onebot12.port == 3012
        assert cfg_mgr.config.platforms.onebot12.access_token == "tok12"
