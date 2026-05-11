from __future__ import annotations

import os
from typing import Any, AsyncIterator, Iterator

import openai

from myreactagent.schemas.messages import Message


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
        else:
            try:
                import litellm  # noqa: F401
            except ImportError:
                from myreactagent.exceptions import LiteLLMNotInstalledError
                raise LiteLLMNotInstalledError(self.model)
            self._client = None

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

    async def achat(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
    ) -> Any:
        """非流式异步调用。Phase 2 RESERVED — 当前未实现。"""
        raise NotImplementedError("async interface reserved for Phase 2")

    async def achat_stream(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
    ) -> AsyncIterator[Any]:
        """流式异步调用。Phase 2 RESERVED — 当前未实现。"""
        raise NotImplementedError("async interface reserved for Phase 2")
        yield  # 使生成器类型签名合法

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
