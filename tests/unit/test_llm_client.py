"""LLMClient 非流式单元测试（mock openai.OpenAI）。"""

import pytest
from unittest.mock import MagicMock, patch

from myreactagent.llm.client import LLMClient
from myreactagent.schemas.messages import Message


def make_completion(finish_reason: str = "stop", content: str = "测试回答", tool_calls=None):
    """构建 mock ChatCompletion 对象。"""
    choice = MagicMock()
    choice.finish_reason = finish_reason
    choice.message.content = content
    choice.message.tool_calls = tool_calls
    completion = MagicMock()
    completion.choices = [choice]
    return completion


class TestLLMClientInit:
    def test_default_model_from_env(self, monkeypatch):
        monkeypatch.setenv("OPENAI_MODEL", "gpt-4o")
        with patch("openai.OpenAI"):
            client = LLMClient()
        assert client.model == "gpt-4o"

    def test_explicit_model_overrides_env(self, monkeypatch):
        monkeypatch.setenv("OPENAI_MODEL", "gpt-4o")
        with patch("openai.OpenAI"):
            client = LLMClient(model="gpt-4o-mini")
        assert client.model == "gpt-4o-mini"

    def test_default_model_fallback(self, monkeypatch):
        monkeypatch.delenv("OPENAI_MODEL", raising=False)
        with patch("openai.OpenAI"):
            client = LLMClient()
        assert client.model == "gpt-4o-mini"

    def test_max_retries_is_3(self):
        with patch("openai.OpenAI") as mock_openai:
            LLMClient()
        call_kwargs = mock_openai.call_args.kwargs
        assert call_kwargs.get("max_retries") == 3

    def test_base_url_from_env(self, monkeypatch):
        monkeypatch.setenv("OPENAI_BASE_URL", "https://custom.api.com")
        with patch("openai.OpenAI") as mock_openai:
            LLMClient()
        call_kwargs = mock_openai.call_args.kwargs
        assert call_kwargs.get("base_url") == "https://custom.api.com"

    def test_no_base_url_when_not_set(self, monkeypatch):
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        with patch("openai.OpenAI") as mock_openai:
            LLMClient()
        call_kwargs = mock_openai.call_args.kwargs
        assert "base_url" not in call_kwargs


class TestLLMClientChat:
    def setup_method(self):
        with patch("openai.OpenAI"):
            self.client = LLMClient(model="gpt-4o-mini")

    def test_chat_finish_reason_stop(self):
        completion = make_completion(finish_reason="stop", content="最终答案")
        self.client._client.chat.completions.create.return_value = completion

        messages = [Message(role="user", content="你好")]
        result = self.client.chat(messages)

        assert result.choices[0].finish_reason == "stop"
        assert result.choices[0].message.content == "最终答案"

    def test_chat_finish_reason_tool_calls(self):
        tool_call = MagicMock()
        tool_call.id = "call_123"
        tool_call.function.name = "add"
        tool_call.function.arguments = '{"a": 1, "b": 2}'
        completion = make_completion(finish_reason="tool_calls", tool_calls=[tool_call])
        self.client._client.chat.completions.create.return_value = completion

        messages = [Message(role="user", content="计算 1+2")]
        result = self.client.chat(messages, tools=[{"type": "function", "function": {"name": "add"}}])

        assert result.choices[0].finish_reason == "tool_calls"
        assert result.choices[0].message.tool_calls[0].id == "call_123"

    def test_chat_passes_messages_correctly(self):
        completion = make_completion()
        self.client._client.chat.completions.create.return_value = completion

        messages = [
            Message(role="system", content="系统提示"),
            Message(role="user", content="用户输入"),
        ]
        self.client.chat(messages)

        call_kwargs = self.client._client.chat.completions.create.call_args.kwargs
        assert call_kwargs["model"] == "gpt-4o-mini"
        assert len(call_kwargs["messages"]) == 2
        assert call_kwargs["messages"][0]["role"] == "system"

    def test_chat_no_tools_when_none(self):
        completion = make_completion()
        self.client._client.chat.completions.create.return_value = completion

        self.client.chat([Message(role="user", content="test")])

        call_kwargs = self.client._client.chat.completions.create.call_args.kwargs
        assert "tools" not in call_kwargs

    def test_chat_passes_tools_when_provided(self):
        completion = make_completion()
        self.client._client.chat.completions.create.return_value = completion

        tools = [{"type": "function", "function": {"name": "calc"}}]
        self.client.chat([Message(role="user", content="test")], tools=tools)

        call_kwargs = self.client._client.chat.completions.create.call_args.kwargs
        assert call_kwargs["tools"] == tools


# ── US1：litellm 后端路径测试 ─────────────────────────────────────


def make_litellm_client() -> LLMClient:
    """构造 litellm 路径的 LLMClient，mock litellm 模块使其可用。"""
    with patch("myreactagent.llm.client.LLMClient.__init__.__globals__", {}):
        pass
    import sys
    import types
    fake_litellm = types.ModuleType("litellm")
    fake_litellm.completion = MagicMock()
    sys.modules.setdefault("litellm", fake_litellm)
    with patch.dict("sys.modules", {"litellm": fake_litellm}):
        client = LLMClient(model="anthropic/claude-opus-4-7")
    client._litellm_mock = fake_litellm
    return client


class TestLiteLLMBackend:
    """US1: litellm 后端非流式、流式、工具调用路径测试。"""

    def setup_method(self):
        import sys
        import types
        self.fake_litellm = types.ModuleType("litellm")
        self.fake_litellm.completion = MagicMock()
        self._patcher = patch.dict("sys.modules", {"litellm": self.fake_litellm})
        self._patcher.start()
        self.client = LLMClient(model="anthropic/claude-opus-4-7")

    def teardown_method(self):
        self._patcher.stop()

    def test_litellm_chat_success(self):
        """litellm 非流式调用：返回值透传给调用方。"""
        mock_response = make_completion(content="Claude 回答")
        self.fake_litellm.completion.return_value = mock_response

        result = self.client.chat([Message(role="user", content="你好")])

        assert result is mock_response
        self.fake_litellm.completion.assert_called_once()
        call_kwargs = self.fake_litellm.completion.call_args.kwargs
        assert call_kwargs["model"] == "anthropic/claude-opus-4-7"
        assert call_kwargs["num_retries"] == 3

    def test_litellm_chat_with_tools(self):
        """litellm 工具调用：tools 参数正确传入 litellm.completion。"""
        self.fake_litellm.completion.return_value = make_completion()
        tools = [{"type": "function", "function": {"name": "calc"}}]

        self.client.chat([Message(role="user", content="计算")], tools=tools)

        call_kwargs = self.fake_litellm.completion.call_args.kwargs
        assert call_kwargs["tools"] == tools

    def test_litellm_stream_success(self):
        """litellm 流式调用：chunk 迭代器正确返回。"""
        chunk1 = MagicMock()
        chunk1.choices = [MagicMock()]
        chunk1.choices[0].delta.content = "Hello"
        chunk2 = MagicMock()
        chunk2.choices = [MagicMock()]
        chunk2.choices[0].delta.content = " World"
        self.fake_litellm.completion.return_value = iter([chunk1, chunk2])

        chunks = list(self.client.chat_stream([Message(role="user", content="流式测试")]))

        assert len(chunks) == 2
        assert chunks[0].choices[0].delta.content == "Hello"
        assert chunks[1].choices[0].delta.content == " World"

    def test_litellm_stream_empty_choices(self):
        """litellm 流式调用：空 choices 的 chunk 被跳过，不抛 IndexError（spec Edge Case 4）。"""
        empty_chunk = MagicMock()
        empty_chunk.choices = []
        normal_chunk = MagicMock()
        normal_chunk.choices = [MagicMock()]
        normal_chunk.choices[0].delta.content = "正常内容"
        self.fake_litellm.completion.return_value = iter([empty_chunk, normal_chunk])

        chunks = list(self.client.chat_stream([Message(role="user", content="空 chunk 测试")]))

        assert len(chunks) == 1
        assert chunks[0].choices[0].delta.content == "正常内容"


# ── US2：后端路由检测与向后兼容测试 ────────────────────────────────


class TestBackendRouting:
    """US2: model 名称路由规则 + openai 后端向后兼容验证。"""

    def test_litellm_model_detection(self):
        """model 含 '/' 时 _use_litellm=True。"""
        import sys
        import types
        fake_litellm = types.ModuleType("litellm")
        with patch.dict("sys.modules", {"litellm": fake_litellm}):
            client = LLMClient(model="anthropic/claude-opus-4-7")
        assert client._use_litellm is True

    def test_openai_model_detection(self):
        """model 不含 '/' 时 _use_litellm=False，使用 openai SDK。"""
        with patch("openai.OpenAI"):
            client = LLMClient(model="gpt-4o-mini")
        assert client._use_litellm is False
        assert client._client is not None

    def test_multiple_slash_model(self):
        """多斜杠 model（如 azure/openai/gpt-4o）走 litellm 路径。"""
        import sys
        import types
        fake_litellm = types.ModuleType("litellm")
        with patch.dict("sys.modules", {"litellm": fake_litellm}):
            client = LLMClient(model="azure/openai/gpt-4o")
        assert client._use_litellm is True
        assert client.model == "azure/openai/gpt-4o"


# ── US3：依赖缺失异常与 api_key 透传测试 ───────────────────────────


class TestLiteLLMNotInstalled:
    """US3: litellm 未安装时 fail-fast + api_key 透传验证。"""

    def test_litellm_not_installed_at_init(self):
        """litellm 未安装时，LLMClient 构造即抛 LiteLLMNotInstalledError（不等到 chat() 调用）。"""
        from myreactagent.exceptions import LiteLLMNotInstalledError
        import sys
        with patch.dict("sys.modules", {"litellm": None}):
            with pytest.raises(LiteLLMNotInstalledError) as exc_info:
                LLMClient(model="anthropic/claude-opus-4-7")
        assert "pip install myreactagent[litellm]" in str(exc_info.value)
        assert "anthropic/claude-opus-4-7" in str(exc_info.value)

    def test_litellm_api_key_forwarded(self):
        """api_key 构造参数透传给 litellm.completion(api_key=...)。"""
        import sys
        import types
        fake_litellm = types.ModuleType("litellm")
        fake_litellm.completion = MagicMock(return_value=make_completion())
        with patch.dict("sys.modules", {"litellm": fake_litellm}):
            client = LLMClient(model="anthropic/claude-opus-4-7", api_key="sk-test-key")
            client.chat([Message(role="user", content="测试")])

        call_kwargs = fake_litellm.completion.call_args.kwargs
        assert call_kwargs.get("api_key") == "sk-test-key"
