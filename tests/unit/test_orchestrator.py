"""OrchestratorAgent 单元测试（T017）。"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from myreactagent.agent.orchestrator import OrchestratorAgent
from myreactagent.agent.react import ReactAgent
from myreactagent.exceptions import AllSubAgentsFailed, OrchestratorDepthError
from myreactagent.schemas.subtask import SubTaskResult


def _make_agent(answer: str = "ok") -> ReactAgent:
    """创建 mock arun 的 ReactAgent。"""
    agent = ReactAgent(model="gpt-4o-mini", api_key="test")
    agent.arun = AsyncMock(return_value=answer)
    return agent


def _make_summary_resp(content: str = "summary") -> MagicMock:
    choice = MagicMock()
    choice.message.content = content
    choice.finish_reason = "stop"
    resp = MagicMock()
    resp.choices = [choice]
    return resp


# ── T017-1: 并行模式收集结果 ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_parallel_gathers_results():
    """并行模式使用 asyncio.gather 并发执行所有子 Agent。"""
    agent_a = _make_agent("answer_a")
    agent_b = _make_agent("answer_b")

    orch = OrchestratorAgent(
        tasks=[
            {"agent": agent_a, "task": "task_a"},
            {"agent": agent_b, "task": "task_b"},
        ],
        model="gpt-4o-mini",
        api_key="test",
    )

    with patch.object(orch._llm, "achat", AsyncMock(return_value=_make_summary_resp("combined"))):
        result = await orch._run_async("综合回答")

    assert result == "combined"
    agent_a.arun.assert_awaited_once_with("task_a")
    agent_b.arun.assert_awaited_once_with("task_b")


# ── T017-2: 并行模式部分失败 ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_parallel_one_failure():
    """部分子 Agent 失败时，汇总 LLM 仍被调用（包含失败说明）。"""
    agent_a = _make_agent("answer_a")
    agent_b = ReactAgent(model="gpt-4o-mini", api_key="test")
    agent_b.arun = AsyncMock(side_effect=RuntimeError("boom"))

    orch = OrchestratorAgent(
        tasks=[
            {"agent": agent_a, "task": "task_a"},
            {"agent": agent_b, "task": "task_b"},
        ],
        model="gpt-4o-mini",
        api_key="test",
    )

    achat_mock = AsyncMock(return_value=_make_summary_resp("partial"))
    with patch.object(orch._llm, "achat", achat_mock):
        result = await orch._run_async("综合回答")

    assert result == "partial"
    # 确认汇总 LLM 收到了包含失败说明的上下文
    call_args = achat_mock.call_args
    context_msg = call_args[0][0][-1].content  # 最后一条消息
    assert "执行失败" in context_msg


# ── T017-3: 全部失败抛出 AllSubAgentsFailed ────────────────────────────────

@pytest.mark.asyncio
async def test_parallel_all_failure_raises():
    """所有子 Agent 失败时抛出 AllSubAgentsFailed。"""
    agent_a = ReactAgent(model="gpt-4o-mini", api_key="test")
    agent_a.arun = AsyncMock(side_effect=RuntimeError("err_a"))
    agent_b = ReactAgent(model="gpt-4o-mini", api_key="test")
    agent_b.arun = AsyncMock(side_effect=ValueError("err_b"))

    orch = OrchestratorAgent(
        tasks=[
            {"agent": agent_a, "task": "task_a"},
            {"agent": agent_b, "task": "task_b"},
        ],
        model="gpt-4o-mini",
        api_key="test",
    )

    with pytest.raises(AllSubAgentsFailed) as exc_info:
        await orch._run_async("综合回答")

    assert len(exc_info.value.errors) == 2


# ── T017-4: 串行模式注入前置结果 ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_serial_injects_prior_output():
    """串行模式第二个 Agent 执行时 _set_system_prompt_temporarily 被调用。"""
    agent_a = _make_agent("prior_result")
    agent_b = _make_agent("final_result")

    original_b_prompt = "original prompt b"
    agent_b.system_prompt = original_b_prompt

    injected_prompts = []

    original_ctx = agent_b._set_system_prompt_temporarily

    def _capture_ctx(new_prompt):
        injected_prompts.append(new_prompt)
        return original_ctx(new_prompt)

    orch = OrchestratorAgent(
        tasks=[
            {"agent": agent_a, "task": "task_a"},
            {"agent": agent_b, "task": "task_b"},
        ],
        mode="serial",
        model="gpt-4o-mini",
        api_key="test",
    )

    with (
        patch.object(agent_b, "_set_system_prompt_temporarily", side_effect=_capture_ctx),
        patch.object(orch._llm, "achat", AsyncMock(return_value=_make_summary_resp())),
    ):
        await orch._run_async("综合")

    assert len(injected_prompts) == 1
    assert "prior_result" in injected_prompts[0]
    assert "## 前置任务结果" in injected_prompts[0]


# ── T017-5: 串行模式恢复原始 system_prompt ───────────────────────────────────

def test_serial_prompt_restored_after_run():
    """串行模式执行后，子 Agent 的 system_prompt 已恢复到原始值。"""
    agent_a = _make_agent("some output")
    agent_b = _make_agent("final")
    agent_b.system_prompt = "original"

    orch = OrchestratorAgent(
        tasks=[
            {"agent": agent_a, "task": "task_a"},
            {"agent": agent_b, "task": "task_b"},
        ],
        mode="serial",
        model="gpt-4o-mini",
        api_key="test",
    )

    import asyncio
    with patch.object(orch._llm, "achat", AsyncMock(return_value=_make_summary_resp())):
        asyncio.run(orch._run_async("综合"))

    assert agent_b.system_prompt == "original"


# ── T017-6: 串行模式前置截断 >2000 字符 ──────────────────────────────────────

def test_serial_prior_truncation():
    """前置任务输出超过 2000 字符时被截断并加 ...[已截断]。"""
    long_output = "x" * 3000
    injected = OrchestratorAgent._build_prior_injection(long_output)

    assert injected is not None
    assert "...[已截断]" in injected
    assert len(injected) < 3000 + 100  # 确实被截断了


# ── T017-7: 超时转为失败结果 ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_timeout_yields_failure():
    """子 Agent 超时时返回 success=False 的 SubTaskResult，而不是抛出异常。"""

    async def _slow(task: str):
        await asyncio.sleep(10)
        return "never"

    agent = ReactAgent(model="gpt-4o-mini", api_key="test")
    agent.arun = AsyncMock(side_effect=_slow)

    orch = OrchestratorAgent(
        tasks=[{"agent": agent, "task": "slow task"}],
        timeout=0.01,  # 10ms 超时
        model="gpt-4o-mini",
        api_key="test",
    )

    import asyncio
    result = await orch._run_sub_agent(agent, "slow task", "agent-0")
    assert not result.success
    assert "Timeout" in result.error


# ── T017-8: run_stream() 汇总阶段 yield ──────────────────────────────────────

def test_run_stream_yields_tokens():
    """run_stream() 子 Agent 阶段完成后，汇总阶段逐 token yield。"""
    agent_a = _make_agent("answer_a")

    orch = OrchestratorAgent(
        tasks=[{"agent": agent_a, "task": "task_a"}],
        model="gpt-4o-mini",
        api_key="test",
    )

    async def _fake_stream(messages, **kwargs):
        for content in ["hello", " ", "world"]:
            chunk = MagicMock()
            chunk.choices = [MagicMock()]
            chunk.choices[0].delta.content = content
            yield chunk

    with patch.object(orch._llm, "achat_stream", side_effect=_fake_stream):
        tokens = list(orch.run_stream("综合回答"))

    assert "".join(tokens) == "hello world"


# ── T017-9: 嵌套深度限制 ─────────────────────────────────────────────────────

def test_depth_limit_raises():
    """_depth >= max_depth 时构造抛出 OrchestratorDepthError。"""
    agent = _make_agent()

    with pytest.raises(OrchestratorDepthError):
        OrchestratorAgent(
            tasks=[{"agent": agent, "task": "t"}],
            _depth=3,
            max_depth=3,
        )


# ── T017-10: 子 Agent 历史隔离 ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_sub_agent_history_isolation():
    """每个子 Agent 的 memory 完全独立，互不干扰。"""
    agent_a = ReactAgent(model="gpt-4o-mini", api_key="test")
    agent_b = ReactAgent(model="gpt-4o-mini", api_key="test")

    agent_a.arun = AsyncMock(return_value="ans_a")
    agent_b.arun = AsyncMock(return_value="ans_b")

    orch = OrchestratorAgent(
        tasks=[
            {"agent": agent_a, "task": "task_a"},
            {"agent": agent_b, "task": "task_b"},
        ],
        model="gpt-4o-mini",
        api_key="test",
    )

    with patch.object(orch._llm, "achat", AsyncMock(return_value=_make_summary_resp())):
        await orch._run_async("综合")

    # 子 Agent 的 memory 不共享——_memory 是各自独立的对象
    assert agent_a._memory is not agent_b._memory
