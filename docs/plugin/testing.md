# 插件测试指南（TestBot）

> 返回 [插件开发总览](./README.md) · 上一篇：[进阶能力与扩展](./advanced.md)

## 插件测试工具（bot.testing）

框架内置 `bot.testing` 包，无需启动真实 Bot 即可用 pytest 模拟消息事件、加载插件、断言回复。插件作者可在自己项目中编写：

```python
# tests/test_my_plugin.py
import pytest
from bot.testing import TestBot, private_message, group_message


@pytest.fixture
def bot():
    return TestBot()  # 轻量测试环境（默认 10001 为管理员）


async def test_ping(bot):
    await bot.load_plugin("my_plugin")  # 模块路径，须可 import
    reply = await bot.send(private_message("/ping"))
    assert reply == "pong"


async def test_group_and_permission(bot):
    await bot.load_plugin("my_plugin")
    reply = await bot.send(group_message("/admin", user_id=99999, group_id=20001))
    assert reply is None  # 非管理员被权限拦截
```

**TestBot 常用 API：**

| 方法/属性                                       | 说明                                       |
| ------------------------------------------- | ---------------------------------------- |
| `await load_plugin(module_path)`            | 加载插件模块（完整链路：依赖解析 + on\_load）             |
| `await send(event)`                         | 发送事件，返回 Bot 回复（str），无回复返回 None           |
| `await send_private(text, user_id=10001)`   | 发送私聊消息                                   |
| `await send_group(text, user_id, group_id)` | 发送群聊消息                                   |
| `sent_messages`                             | 插件主动发送的所有消息 `[(type, target, text)]`     |
| `api_calls`                                 | 插件调用过的所有 OneBot API `[(action, params)]` |
| `get_plugin(name)`                          | 获取已加载插件实例                                |
| `await cleanup()`                           | 卸载插件并清空会话状态                              |

**事件构造器：**

| 函数                                                                 | 说明                         |
| ------------------------------------------------------------------ | -------------------------- |
| `private_message(text, user_id=10001, at_bot=False)`               | 私聊消息（v11 段）                |
| `group_message(text, user_id=10001, group_id=20001, at_bot=False)` | 群聊消息（v11 段）                |
| `make_message_event(text, ...)`                                    | 通用消息事件（支持 images、sender 等） |
| `make_notice_event(notice_type, ...)`                              | 通知事件（如 `group_increase`）   |
| `make_request_event(request_type, ...)`                            | 请求事件（如 `friend` / `group`） |

> OneBot 12 事件/测试构造器见 `make_v12_message_event` / `make_v12_notice_event` / `make_v12_request_event`（构造 `type`/`detail_type` 的 v12 事件，其中消息段为 v12 标准段：`mention`/`image(file_id)` 等）。两类事件均可被 Dispatcher 以双模归一化正确解析。

**特性：**

- 完整走 Dispatcher 调度链路（Matcher + 旧式 `on_message` 回退），与生产行为一致

- 会话状态（`ctx.session_state`）、依赖注入、插件级配置均可用

- 默认 `FakeConfig` 的 `admin_users=[10001]`，可传入自定义 config 覆盖

- 插件主动发送的消息记录在 `sent_messages`，便于断言
