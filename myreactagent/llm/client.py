from __future__ import annotations

import os
from typing import Any, AsyncIterator, Iterator

import openai

from myreactagent.schemas.messages import Message

_UNSET = object()  # 懒加载哨兵


class LLMClient:
    """LLM 调用层，支持 openai SDK 和 litellm 双后端。

    model 名称含 '/' 时自动路由到 litellm（如 anthropic/claude-opus-4-7）；
    不含 '/' 时使用 openai SDK（如 gpt-4o-mini），向后完全兼容。
    """

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.model = model or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"
        self._use_litellm = "/" in self.model
        self._api_key = api_key

        if not self._use_litellm:
            resolved_base_url = base_url or os.environ.get("OPENAI_BASE_URL")
            resolved_api_key = api_key or os.environ.get("OPENAI_API_KEY")
            kwargs: dict = {"max_retries": 3}
            if resolved_base_url:
                kwargs["base_url"] = resolved_base_url
            if resolved_api_key:
                kwargs["api_key"] = resolved_api_key
            self._client = openai.OpenAI(**kwargs)
            self._openai_kwargs = kwargs  # 复用给 AsyncOpenAI
        else:
            try:
                import litellm  # noqa: F401
            except ImportError:
                from myreactagent.exceptions import LiteLLMNotInstalledError
                raise LiteLLMNotInstalledError(self.model)
            self._client = None
            self._openai_kwargs = {}
        self._async_client: openai.AsyncOpenAI | None = None  # 懒加载

    def chat(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
    ) -> Any:
        """非流式调用，返回与 openai ChatCompletion 鸭子类型兼容的响应对象。"""
        if self._use_litellm:
            return self._chat_via_litellm(messages, tools)
        return self._chat_via_openai(messages, tools)

    def chat_stream(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
    ) -> Iterator[Any]:
        """流式调用，返回与 openai ChatCompletionChunk 鸭子类型兼容的 chunk 迭代器。"""
        if self._use_litellm:
            return self._stream_via_litellm(messages, tools)
        return self._stream_via_openai(messages, tools)

    def _get_async_client(self) -> openai.AsyncOpenAI:
        """懒加载 AsyncOpenAI 客户端（仅 openai 后端使用）。"""
        if self._async_client is None:
            self._async_client = openai.AsyncOpenAI(**self._openai_kwargs)
        return self._async_client

    async def achat(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
    ) -> Any:
        """非流式异步调用，返回与 openai ChatCompletion 鸭子类型兼容的响应对象。"""
        if self._use_litellm:
            return await self._achat_via_litellm(messages, tools)
        return await self._achat_via_openai(messages, tools)

    async def achat_stream(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
    ) -> AsyncIterator[Any]:
        """流式异步调用，逐 chunk yield。"""
        if self._use_litellm:
            async for chunk in self._astream_via_litellm(messages, tools):
                yield chunk
        else:
            async for chunk in self._astream_via_openai(messages, tools):
                yield chunk

    # ── 私有方法：openai 后端 ──────────────────────────────────────

    def _chat_via_openai(self, messages: list[Message], tools: list[dict] | None) -> Any:
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {"model": self.model, "messages": openai_messages}
        if tools:
            kwargs["tools"] = tools
        return self._client.chat.completions.create(**kwargs)

    def _stream_via_openai(self, messages: list[Message], tools: list[dict] | None) -> Iterator[Any]:
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {"model": self.model, "messages": openai_messages, "stream": True}
        if tools:
            kwargs["tools"] = tools
        return self._client.chat.completions.create(**kwargs)

    # ── 私有方法：litellm 后端 ────────────────────────────────────

    def _chat_via_litellm(self, messages: list[Message], tools: list[dict] | None) -> Any:
        import litellm
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {"model": self.model, "messages": openai_messages, "num_retries": 3}
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if tools:
            kwargs["tools"] = tools
        return litellm.completion(**kwargs)

    def _stream_via_litellm(self, messages: list[Message], tools: list[dict] | None) -> Iterator[Any]:
        import litellm
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {
            "model": self.model,
            "messages": openai_messages,
            "stream": True,
            "num_retries": 3,
        }
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if tools:
            kwargs["tools"] = tools
        for chunk in litellm.completion(**kwargs):
            if not chunk.choices:  # 过滤空 choices chunk，防止 IndexError
                continue
            yield chunk

    # ── 私有方法：异步 openai 后端 ────────────────────────────────

    async def _achat_via_openai(self, messages: list[Message], tools: list[dict] | None) -> Any:
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {"model": self.model, "messages": openai_messages}
        if tools:
            kwargs["tools"] = tools
        return await self._get_async_client().chat.completions.create(**kwargs)

    async def _astream_via_openai(self, messages: list[Message], tools: list[dict] | None) -> AsyncIterator[Any]:
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {"model": self.model, "messages": openai_messages, "stream": True}
        if tools:
            kwargs["tools"] = tools
        async with await self._get_async_client().chat.completions.create(**kwargs) as stream:
            async for chunk in stream:
                yield chunk

    # ── 私有方法：异步 litellm 后端 ───────────────────────────────

    async def _achat_via_litellm(self, messages: list[Message], tools: list[dict] | None) -> Any:
        import litellm
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {"model": self.model, "messages": openai_messages, "num_retries": 3}
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if tools:
            kwargs["tools"] = tools
        return await litellm.acompletion(**kwargs)

    async def _astream_via_litellm(self, messages: list[Message], tools: list[dict] | None) -> AsyncIterator[Any]:
        import litellm
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs: dict = {
            "model": self.model,
            "messages": openai_messages,
            "stream": True,
            "num_retries": 3,
        }
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if tools:
            kwargs["tools"] = tools
        response = await litellm.acompletion(**kwargs)
        async for chunk in response:
            if not chunk.choices:  # 过滤空 choices chunk
                continue
            yield chunk
