# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""LLM 管理器测试

使用 FakeAdapter / FakeDB 隔离网络与数据库，验证：
- 会话管理：session key、DB 懒加载、clear_session（单/全/参数错误）
- Token 估算：字符降级 + 缓存
- 历史裁剪：条数裁剪、摘要压缩（开关/阈值/持久化）
- chat：正常、失败回滚、空回复回滚、Function Calling（chat_with_tools）
- chat_stream：正常流式、空流回滚
- reload / close / check_availability
"""

from types import SimpleNamespace

import pytest

from bot.config import LLMConfig
from bot.core.tasks import await_pending_tasks
from bot.llm.adapter import ChatResult, LLMAdapter
from bot.llm.manager import LLMManager
from bot.llm.tools import ToolRegistry


class FakeAdapter(LLMAdapter):
    """可控回复/错误/工具调用序列的假适配器"""

    def __init__(
        self,
        reply: str = "ok",
        usage: dict | None = None,
        tool_calls=None,
        tool_calls_sequence: list | None = None,
        fail: bool = False,
        stream_chunks: list[str] | None = None,
        availability: bool = True,
    ):
        self.reply = reply
        self.usage = usage
        self.tool_calls = tool_calls
        self.tool_calls_sequence = tool_calls_sequence
        self.fail = fail
        self.stream_chunks = stream_chunks if stream_chunks is not None else ["你", "好"]
        self.availability = availability
        self.calls: list[dict] = []
        self.last_error = ""
        self._tc_call = 0

    @property
    def provider_name(self) -> str:
        return "fake"

    @property
    def model(self) -> str:
        return "fake-model"

    async def chat_detail(
        self,
        messages,
        system_prompt=None,
        max_tokens=2048,
        temperature=0.7,
        tools=None,
        images=None,
        **kwargs,
    ):
        self.calls.append(
            {"messages": messages, "tools": tools, "images": images, "system_prompt": system_prompt}
        )
        if self.fail:
            raise RuntimeError("llm boom")
        if self.tool_calls_sequence is not None:
            idx = min(self._tc_call, len(self.tool_calls_sequence) - 1)
            self._tc_call += 1
            tc = self.tool_calls_sequence[idx]
        else:
            tc = self.tool_calls
        return ChatResult(content=self.reply, usage=self.usage, tool_calls=tc)

    async def chat(
        self,
        messages,
        system_prompt=None,
        max_tokens=2048,
        temperature=0.7,
        tools=None,
        images=None,
        **kwargs,
    ):
        r = await self.chat_detail(
            messages, system_prompt, max_tokens, temperature, tools, images, **kwargs
        )
        return r.content

    async def chat_stream(
        self, messages, system_prompt=None, max_tokens=2048, temperature=0.7, **kwargs
    ):
        for c in self.stream_chunks:
            yield c

    async def check_availability(self):
        return self.availability

    async def close(self):
        pass


class FakeDB:
    """内存版 Database 替身（仅实现 manager 用到的接口）"""

    def __init__(self):
        self.sessions: list[tuple[str, str, str]] = []  # (key, role, content)
        self.usage: list[dict] = []

    async def get_sessions(self, key, limit=0):
        rows = [{"role": r, "content": c} for k, r, c in self.sessions if k == key]
        return rows[-limit:] if limit else rows

    async def save_session(self, key, role, content):
        self.sessions.append((key, role, content))

    async def clear_sessions(self, key=None):
        if key is None:
            self.sessions.clear()
        else:
            self.sessions = [s for s in self.sessions if s[0] != key]

    async def trim_sessions(self, key, max_msgs):
        rows = [s for s in self.sessions if s[0] == key]
        if len(rows) > max_msgs:
            self.sessions = [s for s in self.sessions if s[0] != key] + rows[-max_msgs:]

    async def delete_last_session(self, key, role):
        for i in range(len(self.sessions) - 1, -1, -1):
            if self.sessions[i][0] == key and self.sessions[i][1] == role:
                self.sessions.pop(i)
                break

    async def save_usage(self, **kw):
        self.usage.append(kw)


@pytest.fixture
def config() -> LLMConfig:
    return LLMConfig(provider="openai", model="gpt-4o-mini", api_key="k")


@pytest.fixture
def manager(config) -> LLMManager:
    m = LLMManager(config=config, db=None, usage_tracking=True)
    m._adapter = FakeAdapter()
    return m


@pytest.fixture(autouse=True)
async def _flush_background_tasks():
    """每个测试后回收 fire-and-forget 的后台任务，避免泄漏"""
    yield
    await await_pending_tasks(0.5)


# ---------- 会话 key ----------


def test_session_key(manager):
    assert manager._session_key("private", 0, 100) == "private:100"
    assert manager._session_key("group", 200, 100) == "group:200:100"
    assert manager._session_key("other", 200, 100) == "group:200:100"


# ---------- chat ----------


async def test_chat_ok(manager):
    db = FakeDB()
    manager._db = db
    reply = await manager.chat("你好", message_type="private", user_id=1, user_name="Alice")
    assert reply == "ok"
    roles = [m["role"] for m in manager._sessions["private:1"]]
    assert roles == ["user", "assistant"]
    assert manager._sessions["private:1"][-1]["content"] == "ok"
    assert ("private:1", "user", "你好") in db.sessions
    assert ("private:1", "assistant", "ok") in db.sessions


async def test_chat_usage_tracking(manager):
    db = FakeDB()
    manager._db = db
    manager._adapter = FakeAdapter(usage={"prompt_tokens": 10, "completion_tokens": 5})
    await manager.chat("hi", message_type="private", user_id=1)
    assert db.usage and db.usage[-1]["prompt_tokens"] == 10
    assert db.usage[-1]["completion_tokens"] == 5
    assert db.usage[-1]["source"] == "chat"
    assert db.usage[-1]["user_id"] == 1


async def test_chat_usage_disabled(manager):
    db = FakeDB()
    manager._db = db
    manager._usage_tracking = False
    manager._adapter = FakeAdapter(usage={"prompt_tokens": 1, "completion_tokens": 1})
    await manager.chat("hi", message_type="private", user_id=1)
    assert db.usage == []


async def test_chat_failure_rolls_back(manager):
    db = FakeDB()
    manager._db = db
    manager._adapter = FakeAdapter(fail=True)
    reply = await manager.chat("hi", message_type="private", user_id=1)
    assert reply is None
    assert manager._sessions.get("private:1") in (None, [])
    assert db.sessions == []


async def test_chat_empty_reply_rolls_back(manager):
    db = FakeDB()
    manager._db = db
    manager._adapter = FakeAdapter(reply="")
    reply = await manager.chat("hi", message_type="private", user_id=1)
    assert reply is None
    assert manager._sessions.get("private:1") in (None, [])
    assert db.sessions == []


async def test_chat_lazy_loads_from_db(manager):
    db = FakeDB()
    db.sessions = [("private:1", "user", "old1"), ("private:1", "assistant", "old2")]
    manager._db = db
    await manager.chat("new", message_type="private", user_id=1)
    roles = [m["role"] for m in manager._sessions["private:1"]]
    assert roles == ["user", "assistant", "user", "assistant"]
    assert manager._sessions["private:1"][-1]["content"] == "ok"


async def test_chat_system_prompt_override(manager):
    await manager.chat("hi", message_type="private", user_id=1, system_prompt="覆盖提示词")
    assert manager._adapter.calls[-1]["system_prompt"] == "覆盖提示词"


# ---------- clear_session ----------


async def test_clear_session_requires_user_id(manager):
    with pytest.raises(ValueError):
        await manager.clear_session(message_type="private")


async def test_clear_session_one(manager):
    await manager.chat("a", message_type="private", user_id=1)
    await manager.chat("b", message_type="private", user_id=2)
    await manager.clear_session(message_type="private", user_id=1)
    assert "private:1" not in manager._sessions
    assert "private:2" in manager._sessions


async def test_clear_session_all(manager):
    db = FakeDB()
    manager._db = db
    await manager.chat("a", message_type="private", user_id=1)
    await manager.chat("a", message_type="group", group_id=9, user_id=2)
    await manager.clear_session()
    assert manager._sessions == {}
    assert db.sessions == []


# ---------- token 估算 ----------


def test_estimate_tokens_fallback_and_cache(manager, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no tokenizer")

    import litellm

    monkeypatch.setattr(litellm, "token_counter", boom)
    n = manager._estimate_message_tokens({"role": "user", "content": "你好"})
    assert n == 8  # 2 字符 × 2 + 4 固定开销
    # 缓存命中，不再调用 token_counter
    assert manager._estimate_message_tokens({"role": "user", "content": "你好"}) == n


# ---------- 历史裁剪 ----------


async def test_trim_history_by_count(manager):
    manager._config.max_history = 2  # 上限 4 条
    key = "private:1"
    manager._sessions[key] = [{"role": "user", "content": f"m{i}"} for i in range(6)]
    await manager._trim_history(key)
    assert len(manager._sessions[key]) == 4
    assert manager._sessions[key][-1]["content"] == "m5"


class FakeMemoryProvider:
    """记录调用的记忆提供方替身（不依赖内置 memory 插件）"""

    name = "fake-memory"

    def __init__(self, decision=None, prompt_suffix="", fail=False):
        self.decision = decision
        self.prompt_suffix = prompt_suffix
        self.fail = fail
        self.calls: list[str] = []
        self.manage_kwargs: dict = {}
        self.observed: list[tuple[str, str]] = []
        self.forgotten: list[str] = []

    async def augment_prompt(self, *, session_key, user_id, group_id, query, system_prompt):
        self.calls.append("augment")
        if self.fail:
            raise RuntimeError("memory down")
        return system_prompt + self.prompt_suffix

    async def manage_history(
        self, *, session_key, messages, max_messages, max_tokens, summary, estimate
    ):
        from bot.llm.memory import HistoryDecision

        self.calls.append("manage")
        self.manage_kwargs = {
            "max_messages": max_messages,
            "max_tokens": max_tokens,
            "summary": summary,
            "estimated": estimate(messages),
        }
        if self.decision is not None:
            return self.decision
        return HistoryDecision(messages=messages, rewrite=False)

    async def observe_turn(self, *, session_key, user_id, group_id, user_text, assistant_text):
        self.calls.append("observe")
        self.observed.append((user_text, assistant_text))

    async def forget(self, *, session_key):
        self.calls.append("forget")
        self.forgotten.append(session_key)


async def test_trim_history_rewrite_path_persists_db(manager):
    """提供方要求重写时：内存换成新列表，DB 整体重写，返回 True"""
    from bot.llm.memory import HistoryDecision

    db = FakeDB()
    manager._db = db
    key = "private:1"
    manager._sessions[key] = [{"role": "user", "content": f"m{i}"} for i in range(6)]
    provider = FakeMemoryProvider(
        decision=HistoryDecision(
            messages=[
                {"role": "system", "content": "历史摘要"},
                {"role": "user", "content": "m5"},
            ],
            rewrite=True,
        )
    )
    manager.set_memory_provider(provider)

    assert await manager._trim_history(key) is True
    assert manager._sessions[key][0]["content"] == "历史摘要"
    rows = [s for s in db.sessions if s[0] == key]
    assert [c for _, _, c in rows] == ["历史摘要", "m5"]
    # 策略值对象按 llm.enable_summary / session_summary 组装后传给提供方
    assert provider.manage_kwargs["max_messages"] == manager._config.max_history * 2
    assert provider.manage_kwargs["summary"].enabled is False


async def test_trim_history_passes_summary_policy(manager):
    """启用摘要时，SummaryPolicy.enabled 必须为真，否则插件不会压缩"""
    manager._config.enable_summary = True
    manager.set_memory_provider(FakeMemoryProvider())
    manager._sessions["private:1"] = [{"role": "user", "content": "x"}]
    await manager._trim_history("private:1")
    provider = manager.memory
    assert provider.manage_kwargs["summary"].enabled is True


async def test_chat_uses_provider_prompt_and_observes(manager):
    """chat() 必须使用提供方增强后的系统提示词，并在成功后触发观察"""
    manager._config.enable_tools = False
    manager._adapter = FakeAdapter(reply="回复")
    provider = FakeMemoryProvider(prompt_suffix="\n[记忆] 他喜欢猫")
    manager.set_memory_provider(provider)

    reply = await manager.chat("你好", message_type="private", user_id=7)
    assert reply == "回复"
    assert "augment" in provider.calls
    # 真正下发给适配器的 system_prompt 必须含注入内容
    assert "[记忆] 他喜欢猫" in (manager._adapter.calls[-1]["system_prompt"] or "")
    await await_pending_tasks(0.5)  # observe 是后台任务
    assert provider.observed == [("你好", "回复")]


async def test_augment_prompt_failure_keeps_original(manager):
    """提供方故障时必须原样返回提示词，不能让对话挂掉"""
    manager._config.enable_tools = False
    manager._adapter = FakeAdapter(reply="ok")
    manager.set_memory_provider(FakeMemoryProvider(fail=True))
    assert await manager.chat("hi", message_type="private", user_id=1) == "ok"


async def test_clear_session_forgets_short_term_memory(manager):
    """清会话要连带清短期记忆，但不动长期/永久记忆"""
    provider = FakeMemoryProvider()
    manager.set_memory_provider(provider)
    await manager.clear_session(message_type="private", user_id=3)
    assert provider.forgotten == ["private:3"]


async def test_set_memory_provider_none_restores_fallback(manager):
    """传 None 恢复兜底实现（仅硬裁剪）"""
    from bot.llm.memory import FallbackMemoryProvider

    manager.set_memory_provider(FakeMemoryProvider())
    manager.set_memory_provider(None)
    assert isinstance(manager.memory, FallbackMemoryProvider)


# ---------- Function Calling ----------


def _tool_call(name: str = "my_tool", args: str = "{}", id: str = "t1"):
    return SimpleNamespace(id=id, function=SimpleNamespace(name=name, arguments=args))


async def test_chat_with_tools_loop(manager):
    registry = ToolRegistry()
    calls: list[dict] = []

    async def _tool(**kw):
        calls.append(kw)
        return "done"

    registry.register(
        "my_tool", "测试工具", {"type": "object", "properties": {"x": {"type": "string"}}}, _tool
    )
    manager.set_tool_registry(registry)
    manager._tools_support_cache = True
    tc = _tool_call(args='{"x": 1}')
    manager._adapter = FakeAdapter(reply="final", tool_calls_sequence=[[tc], None])
    reply, usage = await manager.chat_with_tools([{"role": "user", "content": "hi"}])
    assert reply == "final"
    assert calls == [{"x": 1}]  # json.loads('{"x": 1}') → {"x": 1}
    # 工具执行结果回传（工作副本含 tool 消息）
    roles = [m["role"] for m in manager._adapter.calls[-1]["messages"]]
    assert "assistant" in roles and "tool" in roles


async def test_chat_with_tools_bad_args(manager):
    registry = ToolRegistry()
    registry.register("t", "desc", {"type": "object", "properties": {}}, lambda: "x")
    manager.set_tool_registry(registry)
    manager._tools_support_cache = True
    manager._adapter = FakeAdapter(
        reply="r", tool_calls_sequence=[[_tool_call(args="not json")], None]
    )
    reply, _ = await manager.chat_with_tools([{"role": "user", "content": "hi"}])
    assert reply == "r"


async def test_chat_with_tools_max_rounds(manager):
    registry = ToolRegistry()

    async def _tool(**kw):
        return "again"

    registry.register("t", "desc", {"type": "object", "properties": {}}, _tool)
    manager.set_tool_registry(registry)
    manager._tools_support_cache = True
    manager._config.max_tool_rounds = 2
    manager._adapter = FakeAdapter(
        reply="done", tool_calls_sequence=[[_tool_call()], [_tool_call()], [_tool_call()]]
    )
    reply, _ = await manager.chat_with_tools([{"role": "user", "content": "hi"}])
    assert reply == "done"
    # 1 轮工具 + 1 轮收尾 = 2 次调用（收尾轮模型仍返回 tool_calls 时
    # 直接取内容，不再多余地再调一次强制收尾）
    assert len(manager._adapter.calls) == 2
    assert manager._adapter.calls[-1]["tools"] is None


async def test_chat_with_tools_usage_accumulated(manager):
    registry = ToolRegistry()
    registry.register("t", "desc", {"type": "object", "properties": {}}, lambda: "x")
    manager.set_tool_registry(registry)
    manager._tools_support_cache = True
    manager._adapter = FakeAdapter(
        reply="r",
        usage={"prompt_tokens": 5, "completion_tokens": 3},
        tool_calls_sequence=[[_tool_call()], None],
    )
    _, usage = await manager.chat_with_tools([{"role": "user", "content": "hi"}])
    assert usage == {"prompt_tokens": 10, "completion_tokens": 6}  # 两轮累加


# ---------- chat_stream ----------


async def test_chat_stream_ok(manager):
    db = FakeDB()
    manager._db = db
    chunks = []
    async for c in manager.chat_stream("你好", message_type="private", user_id=1):
        chunks.append(c)
    assert "".join(chunks) == "你好"
    roles = [m["role"] for m in manager._sessions["private:1"]]
    assert roles == ["user", "assistant"]
    assert ("private:1", "assistant", "你好") in db.sessions


async def test_chat_stream_empty_rolls_back(manager):
    db = FakeDB()
    manager._db = db
    manager._adapter = FakeAdapter(stream_chunks=[])
    chunks = []
    async for c in manager.chat_stream("hi", message_type="private", user_id=1):
        chunks.append(c)
    assert chunks == []
    assert manager._sessions.get("private:1") in (None, [])
    assert db.sessions == []


async def test_chat_contextvar_bound_and_reset_in_chat_and_stream(manager):
    """chat 与 chat_stream 执行期间通过 ContextVar 暴露会话身份，结束后清理"""
    from bot.llm.tools import get_current_chat_context

    seen: list[tuple[str, int | str]] = []

    class CtxAdapter(FakeAdapter):
        async def chat_detail(self, messages, **kwargs):
            ctx = get_current_chat_context()
            assert ctx is not None
            seen.append((ctx.session_key, ctx.user_id))
            return await super().chat_detail(messages, **kwargs)

        async def chat_stream(self, messages, **kwargs):
            ctx = get_current_chat_context()
            assert ctx is not None
            seen.append((ctx.session_key, ctx.user_id))
            async for c in super().chat_stream(messages, **kwargs):
                yield c

    manager._config.enable_tools = False
    manager._adapter = CtxAdapter()
    assert get_current_chat_context() is None

    await manager.chat("hi", message_type="group", group_id=88, user_id=9)
    assert get_current_chat_context() is None

    async for _ in manager.chat_stream("hello", message_type="private", user_id=7):
        pass
    assert get_current_chat_context() is None
    assert seen == [("group:88:9", 9), ("private:7", 7)]


async def test_chat_stream_rewrite_does_not_duplicate_user_message_in_db(manager):
    """回归：chat_stream 触发摘要重写后不得再独立落库一次用户消息"""
    from bot.llm.memory import HistoryDecision

    db = FakeDB()
    manager._db = db
    key = "private:1"
    db.sessions = [(key, "user", "old1"), (key, "assistant", "old2")]
    provider = FakeMemoryProvider(
        decision=HistoryDecision(
            messages=[
                {"role": "system", "content": "[对话摘要] 历史"},
                {"role": "user", "content": "新消息"},
            ],
            rewrite=True,
        )
    )
    manager.set_memory_provider(provider)

    chunks = []
    async for c in manager.chat_stream("新消息", message_type="private", user_id=1):
        chunks.append(c)
    assert "".join(chunks) == "你好"
    user_rows = [s for s in db.sessions if s == (key, "user", "新消息")]
    assert len(user_rows) == 1


async def test_chat_stream_emits_tool_events_when_tools_enabled(manager):
    """开启 enable_tools 时 chat_stream 走工具循环并回调 start/end 事件"""
    from bot.llm.adapter import ChatResult
    from bot.llm.tools import ToolRegistry

    events: list[dict] = []
    registry = ToolRegistry()
    registry.register(
        name="echo_tool",
        description="echo",
        parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        handler=lambda x="": f"echo:{x}",
    )

    class ToolStreamAdapter(FakeAdapter):
        def __init__(self):
            super().__init__()
            self.round = 0

        async def chat_detail(self, messages, **kwargs):
            self.round += 1
            if self.round == 1:
                return ChatResult(
                    content="",
                    tool_calls=[
                        {
                            "id": "call_1",
                            "function": {"name": "echo_tool", "arguments": '{"x": "hi"}'},
                        }
                    ],
                )
            return ChatResult(content="已完成工具调用")

    manager._config.enable_tools = True
    manager._config.max_tool_rounds = 3
    manager.set_tool_registry(registry)
    manager._adapter = ToolStreamAdapter()

    chunks: list[str] = []
    async for c in manager.chat_stream(
        "测试工具",
        message_type="private",
        user_id=10,
        on_tool_event=events.append,
    ):
        chunks.append(c)

    assert "".join(chunks) == "已完成工具调用"
    assert [e["phase"] for e in events] == ["start", "end"]
    assert events[0]["name"] == "echo_tool"
    assert events[0]["arguments"] == {"x": "hi"}
    assert "echo:hi" in events[1]["result"]
    assert isinstance(events[1]["duration_ms"], float)


async def test_chat_stream_forwards_images_only_when_present(manager):
    """images 非空时才向 adapter.chat_stream 透传，避免破坏不接受 images 的替身"""
    seen_kwargs: list[dict] = []

    class ImgAdapter(FakeAdapter):
        async def chat_stream(self, messages, **kwargs):
            seen_kwargs.append(kwargs)
            yield "ok"

    manager._config.enable_tools = False
    manager._adapter = ImgAdapter()

    async for _ in manager.chat_stream("text only", message_type="private", user_id=1):
        pass
    assert "images" not in seen_kwargs[-1]

    async for _ in manager.chat_stream(
        "with img",
        message_type="private",
        user_id=1,
        images=["data:image/png;base64,iVBORw0KGgo="],
    ):
        pass
    assert seen_kwargs[-1]["images"] == ["data:image/png;base64,iVBORw0KGgo="]


# ---------- reload / close / check_availability ----------


async def test_reload_swaps_config(manager):
    manager._sessions["private:1"] = [{"role": "user", "content": "x"}]
    manager._loaded_sessions.add("private:1")
    new = LLMConfig(provider="deepseek", model="deepseek-chat", api_key="k2")
    await manager.reload(new)
    assert manager._config is new
    # reload 不再清空内存会话：仅调整参数不应重置用户的对话上下文
    assert manager._sessions == {"private:1": [{"role": "user", "content": "x"}]}
    assert manager._loaded_sessions == {"private:1"}
    assert manager.adapter.model == "deepseek-chat"


async def test_close(manager):
    await manager.close()
    assert manager._adapter is None
    assert manager._sessions == {}


async def test_check_availability(manager):
    manager._adapter = FakeAdapter(availability=False)
    manager._adapter.last_error = "bad"
    assert await manager.check_availability() is False
    assert manager.last_error == "bad"
