# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""LLM 模块 - 基于 litellm 的统一大模型调用"""

from .adapter import LLMAdapter
from .events_tools import EventBuffer, register_event_tools
from .litellm_adapter import LiteLLMAdapter
from .manager import LLMManager
from .tools import (
    ChatCallContext,
    ToolRegistry,
    add_reply_attachment,
    current_chat_context,
    get_current_chat_context,
    get_reply_attachments,
    register_builtin_tools,
)

__all__ = [
    "ChatCallContext",
    "LLMAdapter",
    "LiteLLMAdapter",
    "LLMManager",
    "ToolRegistry",
    "add_reply_attachment",
    "current_chat_context",
    "get_current_chat_context",
    "get_reply_attachments",
    "register_builtin_tools",
    "EventBuffer",
    "register_event_tools",
]
