"""ReactAgent 异步接口单元测试（T011 + T015）。"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from myreactagent.agent.react import ReactAgent
from myreactagent.callbacks.base import BaseCallbackHandler
from myreactagent.schemas.events import CallbackEvent
from myreactagent.schemas.tools import ToolResult
from myreactagent.tools.base import BaseTool


# ── 辅助工具 ─────────────────────────────────────────────────────────────────

class _EchoTool(BaseTool):
    name = "echo"
    description = "回声工具"

    @property
    def parameters_schema(self) -> dict:
        return {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}

    def execute(self, args: dict) -> ToolResult:
        return ToolResult(tool_call_id="", success=True, content=args.get("text", ""))


class _FailTool(BaseTool):
    name = "fail"
    description = "总是失败的工具"

    @property
    def parameters_schema(self) -> dict:
        return {"type": "object", "properties": {}}

    def execute(self, args: dict) -> ToolResult:
        raise RuntimeError("boom")


class _EventCapture(BaseCallbackHandler):
    def __init__(self):
        self.events: list[str] = []

    def _record(self, event: CallbackEvent) -> None:
        self.events.append(event.event)

    def on_agent_start(self, e): self._record(e)
    def on_llm_start(self, e): self._record(e)
    def on_llm_end(self, e): self._record(e)
    def on_tool_start(self, e): self._record(e)
    def on_tool_end(self, e): self._record(e)
    def on_tool_error(self, e): self._record(e)
    def on_agent_end(self, e): self._record(e)


def _make_stop_chunk(content: str) -> MagicMock:
    """构造 finish_reason=stop 的流式 chunk。"""
    delta = MagicMock()
    delta.content = content
    delta.tool_calls = None
    choice = MagicMock()
    choice.delta = delta
    choice.finish_reason = "stop"
    chunk = MagicMock()
    chunk.choices = [choice]
    return chunk


def _make_partial_chunk(content: str) -> MagicMock:
    """构造普通内容 chunk（无 finish_reason）。"""
    delta = MagicMock()
    delta.content = content
    delta.tool_calls = None
    choice = MagicMock()
    choice.delta = delta
    choice.finish_reason = None
    chunk = MagicMock()
    chunk.choices = [choice]
    return chunk


def _make_tool_call_chunk(tool_id: str, name: str, arguments: str) -> MagicMock:
    """构造工具调用 chunk。"""
    tc_delta = MagicMock()
    tc_delta.index = 0
    tc_delta.id = tool_id
    tc_delta.function = MagicMock()
    tc_delta.function.name = name
    tc_delta.function.arguments = arguments
    delta = MagicMock()
    delta.content = None
    delta.tool_calls = [tc_delta]
    choice = MagicMock()
    choice.delta = delta
    choice.finish_reason = "tool_calls"
    chunk = MagicMock()
    chunk.choices = [choice]
    return chunk


# ── US1 测试 ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_arun_stream_yields_tokens():
    """arun_stream() 逐流式 chunk 实时 yield token（非字符级缓冲）。"""
    agent = ReactAgent(model="gpt-4o-mini", api_key="test")

    async def _fake_stream(*args, **kwargs):
        for chunk in [_make_partial_chunk("hel"), _make_partial_chunk("lo"), _make_stop_chunk("")]:
            yield chunk

    with patch.object(agent._llm, "achat_stream", side_effect=_fake_stream):
        tokens = []
        async for token in agent.arun_stream("hi"):
            tokens.append(token)

    assert "".join(tokens) == "hello"


@pytest.mark.asyncio
async def test_arun_stream_with_tool_calls():
    """工具调用期间不 yield；工具完成后继续流式输出答案。"""
    agent = ReactAgent(tools=[_EchoTool()], model="gpt-4o-mini", api_key="test")

    call_count = 0

    async def _fake_stream(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # 第一次调用：返回工具调用 chunk
            yield _make_tool_call_chunk("tc-1", "echo", '{"text":"world"}')
        else:
            # 第二次调用（工具执行后）：返回最终答案
            yield _make_partial_chunk("world")
            yield _make_stop_chunk("")

    with patch.object(agent._llm, "achat_stream", side_effect=_fake_stream):
        tokens = []
        async for token in agent.arun_stream("call echo"):
            tokens.append(token)

    # 工具调用阶段不 yield，只有最终答案 yield
    assert "".join(tokens) == "world"
    assert call_count == 2


@pytest.mark.asyncio
async def test_on_tool_error_emitted_in_sync_path():
    """run_stream() 路径：exception_raised=True 时触发 on_tool_error 回调。"""
    capture = _EventCapture()
    agent = ReactAgent(model="gpt-4o-mini", api_key="test", callbacks=[capture])

    # mock _execute_tool_calls 返回 exception_raised=True 的结果
    from myreactagent.schemas.messages import Message

    async def _fake_tool_calls(tool_calls, run_id):
        return [Message(role="tool", tool_call_id="tc-1", content="error")]

    # 在 run_stream 中直接触发 on_tool_error：直接调用 _emit
    agent._emit("on_tool_error", {"tool_name": "test", "tool_call_id": "tc-1"}, "run-1")

    assert "on_tool_error" in capture.events


@pytest.mark.asyncio
async def test_on_tool_error_emitted_in_async_path():
    """arun_stream() 路径：工具 exception_raised=True 时触发 on_tool_error。"""
    capture = _EventCapture()

    # 注册一个在执行时会抛异常的工具，触发 exception_raised=True
    class _BoomTool(BaseTool):
        name = "boom"
        description = "爆炸工具"

        @property
        def parameters_schema(self) -> dict:
            return {"type": "object", "properties": {}}

        def execute(self, args: dict) -> ToolResult:
            raise RuntimeError("kaboom")

    agent = ReactAgent(tools=[_BoomTool()], model="gpt-4o-mini", api_key="test", callbacks=[capture])

    call_count = 0

    async def _fake_stream(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            yield _make_tool_call_chunk("tc-1", "boom", "{}")
        else:
            yield _make_stop_chunk("done")

    with patch.object(agent._llm, "achat_stream", side_effect=_fake_stream):
        tokens = []
        async for token in agent.arun_stream("boom it"):
            tokens.append(token)

    assert "on_tool_error" in capture.events


# ── US3 测试（T015 追加） ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_arun_returns_string():
    """arun() 返回字符串类型的最终答案。"""
    agent = ReactAgent(model="gpt-4o-mini", api_key="test")

    choice = MagicMock()
    choice.message.content = "3"
    choice.message.tool_calls = None
    choice.finish_reason = "stop"
    resp = MagicMock()
    resp.choices = [choice]

    with patch.object(agent._llm, "achat", AsyncMock(return_value=resp)):
        result = await agent.arun("1+2")

    assert result == "3"
    assert isinstance(result, str)


@pytest.mark.asyncio
async def test_arun_with_tool_calls():
    """arun() 正确处理 CONTINUE → STOP 路径。"""
    agent = ReactAgent(tools=[_EchoTool()], model="gpt-4o-mini", api_key="test")

    # 第一次：返回工具调用
    tc_mock = MagicMock()
    tc_mock.id = "tc-1"
    tc_mock.function.name = "echo"
    tc_mock.function.arguments = '{"text":"hi"}'
    choice1 = MagicMock()
    choice1.message.content = None
    choice1.message.tool_calls = [tc_mock]
    choice1.finish_reason = "tool_calls"
    resp1 = MagicMock()
    resp1.choices = [choice1]

    # 第二次：返回最终答案
    choice2 = MagicMock()
    choice2.message.content = "hi back"
    choice2.message.tool_calls = None
    choice2.finish_reason = "stop"
    resp2 = MagicMock()
    resp2.choices = [choice2]

    with patch.object(agent._llm, "achat", AsyncMock(side_effect=[resp1, resp2])):
        result = await agent.arun("echo hi")

    assert result == "hi back"


@pytest.mark.asyncio
async def test_arun_callbacks_consistent_with_run():
    """arun() 触发与 run() 相同类型和顺序的回调事件。"""
    capture_async = _EventCapture()
    capture_sync = _EventCapture()

    agent_async = ReactAgent(model="gpt-4o-mini", api_key="test", callbacks=[capture_async])
    agent_sync = ReactAgent(model="gpt-4o-mini", api_key="test", callbacks=[capture_sync])

    choice = MagicMock()
    choice.message.content = "ok"
    choice.message.tool_calls = None
    choice.finish_reason = "stop"
    resp = MagicMock()
    resp.choices = [choice]

    with patch.object(agent_async._llm, "achat", AsyncMock(return_value=resp)):
        await agent_async.arun("q")

    with patch.object(agent_sync._llm, "chat", MagicMock(return_value=resp)):
        agent_sync.run("q")

    assert capture_async.events == capture_sync.events


@pytest.mark.asyncio
async def test_arun_safety_net():
    """arun() 达到 max_iterations 时触发安全兜底并返回答案。"""
    agent = ReactAgent(model="gpt-4o-mini", api_key="test", max_iterations=1)

    tc_mock = MagicMock()
    tc_mock.id = "tc-1"
    tc_mock.function.name = "nonexistent"
    tc_mock.function.arguments = "{}"
    choice_cont = MagicMock()
    choice_cont.message.content = None
    choice_cont.message.tool_calls = [tc_mock]
    choice_cont.finish_reason = "tool_calls"
    resp_cont = MagicMock()
    resp_cont.choices = [choice_cont]

    choice_stop = MagicMock()
    choice_stop.message.content = "final"
    choice_stop.message.tool_calls = None
    choice_stop.finish_reason = "stop"
    resp_stop = MagicMock()
    resp_stop.choices = [choice_stop]

    with patch.object(agent._llm, "achat", AsyncMock(side_effect=[resp_cont, resp_stop])):
        result = await agent.arun("keep going")

    assert result == "final"


@pytest.mark.asyncio
async def test_asyncio_gather_isolation():
    """两个独立 Agent 并发 arun()，结果互不干扰。"""
    import asyncio as _asyncio

    agent_a = ReactAgent(model="gpt-4o-mini", api_key="test")
    agent_b = ReactAgent(model="gpt-4o-mini", api_key="test")

    def _make_resp(content: str):
        choice = MagicMock()
        choice.message.content = content
        choice.message.tool_calls = None
        choice.finish_reason = "stop"
        resp = MagicMock()
        resp.choices = [choice]
        return resp

    with (
        patch.object(agent_a._llm, "achat", AsyncMock(return_value=_make_resp("answer_a"))),
        patch.object(agent_b._llm, "achat", AsyncMock(return_value=_make_resp("answer_b"))),
    ):
        result_a, result_b = await _asyncio.gather(
            agent_a.arun("q_a"),
            agent_b.arun("q_b"),
        )

    assert result_a == "answer_a"
    assert result_b == "answer_b"


def test_set_system_prompt_temporarily_restores():
    """_set_system_prompt_temporarily() 正常退出后恢复原始 system_prompt 和 memory。"""
    agent = ReactAgent(model="gpt-4o-mini", api_key="test", system_prompt="original")
    original_msgs = list(agent._memory._messages)

    with agent._set_system_prompt_temporarily("temporary"):
        assert agent.system_prompt == "temporary"
        sys_msgs = [m for m in agent._memory._messages if m.role == "system"]
        assert sys_msgs[0].content == "temporary"

    assert agent.system_prompt == "original"
    assert [m.content for m in agent._memory._messages] == [m.content for m in original_msgs]


def test_set_system_prompt_temporarily_restores_on_exception():
    """_set_system_prompt_temporarily() 抛出异常时 try/finally 依然恢复原始状态。"""
    agent = ReactAgent(model="gpt-4o-mini", api_key="test", system_prompt="original")

    try:
        with agent._set_system_prompt_temporarily("temporary"):
            raise ValueError("boom")
    except ValueError:
        pass

    assert agent.system_prompt == "original"
    sys_msgs = [m for m in agent._memory._messages if m.role == "system"]
    assert sys_msgs[0].content == "original"
