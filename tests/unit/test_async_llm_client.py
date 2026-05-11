"""LLMClient 异步接口单元测试（T008）。"""
from __future__ import annotations

import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from myreactagent.llm.client import LLMClient
from myreactagent.schemas.messages import Message


def _make_msg(content: str = "hi") -> Message:
    return Message(role="user", content=content)


def _make_openai_response(content: str = "hello") -> MagicMock:
    choice = MagicMock()
    choice.message.content = content
    choice.message.tool_calls = None
    choice.finish_reason = "stop"
    resp = MagicMock()
    resp.choices = [choice]
    return resp


def _make_chunk(content: str | None = None, finish_reason: str | None = None) -> MagicMock:
    delta = MagicMock()
    delta.content = content
    delta.tool_calls = None
    choice = MagicMock()
    choice.delta = delta
    choice.finish_reason = finish_reason
    chunk = MagicMock()
    chunk.choices = [choice]
    return chunk


# ── T008-1: achat() openai 后端 ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_achat_openai_backend():
    """achat() openai 路径调用 AsyncOpenAI.chat.completions.create。"""
    client = LLMClient(model="gpt-4o-mini", api_key="test-key")
    resp = _make_openai_response("world")

    async_client_mock = MagicMock()
    async_client_mock.chat.completions.create = AsyncMock(return_value=resp)

    with patch.object(client, "_get_async_client", return_value=async_client_mock):
        result = await client.achat([_make_msg()], tools=None)

    assert result.choices[0].message.content == "world"
    async_client_mock.chat.completions.create.assert_awaited_once()
    call_kwargs = async_client_mock.chat.completions.create.call_args[1]
    assert call_kwargs["model"] == "gpt-4o-mini"


# ── T008-2: achat() litellm 后端 ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_achat_litellm_backend():
    """achat() litellm 路径调用 litellm.acompletion。"""
    litellm_mock = MagicMock()
    litellm_mock.acompletion = AsyncMock(return_value=_make_openai_response("litellm answer"))

    with patch.dict(sys.modules, {"litellm": litellm_mock}):
        client = LLMClient(model="anthropic/claude-haiku-4-5-20251001", api_key="test-key")
        result = await client.achat([_make_msg("q")])

    assert result.choices[0].message.content == "litellm answer"
    litellm_mock.acompletion.assert_awaited_once()
    call_kwargs = litellm_mock.acompletion.call_args[1]
    assert call_kwargs["model"] == "anthropic/claude-haiku-4-5-20251001"


# ── T008-3: achat_stream() openai 流式 async generator ──────────────────────

@pytest.mark.asyncio
async def test_achat_stream_openai_backend():
    """achat_stream() openai 路径正确 yield chunk。"""
    client = LLMClient(model="gpt-4o-mini", api_key="test-key")
    chunks = [_make_chunk("hello"), _make_chunk(" world"), _make_chunk(finish_reason="stop")]

    async def _fake_stream():
        for c in chunks:
            yield c

    # AsyncOpenAI stream 是 async context manager，内部用 async for 消费
    stream_cm = MagicMock()
    stream_cm.__aenter__ = AsyncMock(return_value=_fake_stream())
    stream_cm.__aexit__ = AsyncMock(return_value=False)

    async_client_mock = MagicMock()
    async_client_mock.chat.completions.create = AsyncMock(return_value=stream_cm)

    with patch.object(client, "_get_async_client", return_value=async_client_mock):
        received = []
        async for chunk in client.achat_stream([_make_msg()]):
            received.append(chunk)

    assert len(received) == 3
    assert received[0].choices[0].delta.content == "hello"
    assert received[1].choices[0].delta.content == " world"


# ── T008-4: achat_stream() litellm 空 choices 过滤 ──────────────────────────

@pytest.mark.asyncio
async def test_achat_stream_litellm_filters_empty_choices():
    """litellm 流式路径过滤空 choices chunk。"""
    normal_chunk = _make_chunk("hi")
    empty_chunk = MagicMock()
    empty_chunk.choices = []

    async def _fake_aiter():
        yield empty_chunk
        yield normal_chunk

    litellm_mock = MagicMock()
    litellm_mock.acompletion = AsyncMock(return_value=_fake_aiter())

    with patch.dict(sys.modules, {"litellm": litellm_mock}):
        client = LLMClient(model="anthropic/claude-haiku-4-5-20251001", api_key="test-key")
        received = []
        async for chunk in client.achat_stream([_make_msg()]):
            received.append(chunk)

    assert len(received) == 1
    assert received[0].choices[0].delta.content == "hi"


# ── T008-5: litellm 未安装时抛出 LiteLLMNotInstalledError ─────────────────

def test_achat_litellm_not_installed_raises():
    """litellm 未安装时构造 LLMClient 抛出 LiteLLMNotInstalledError。"""
    from myreactagent.exceptions import LiteLLMNotInstalledError

    # 将 litellm 设为 None 使 import 抛出 ImportError（模拟未安装）
    real_litellm = sys.modules.get("litellm")
    sys.modules["litellm"] = None  # type: ignore[assignment]
    try:
        with pytest.raises(LiteLLMNotInstalledError):
            LLMClient(model="anthropic/claude-haiku-4-5-20251001")
    finally:
        if real_litellm is not None:
            sys.modules["litellm"] = real_litellm
        else:
            sys.modules.pop("litellm", None)
