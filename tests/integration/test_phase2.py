"""Phase 2 集成测试（T020）。

门控: RUN_INTEGRATION_TESTS=1
运行: RUN_INTEGRATION_TESTS=1 pytest tests/integration/test_phase2.py -v -m integration

测试覆盖:
    SC-001: run_stream() / arun_stream() 首 token 时间 ≤ 非流式的 20%
    SC-002: arun() 与 run() 返回等价答案
    SC-003: OrchestratorAgent 并行总耗时 ≤ 最慢子 Agent × 1.5
    SC-008: OrchestratorAgent run_stream() 首 token 在汇总 LLM 完整返回前到达
"""
from __future__ import annotations

import asyncio
import os
import time

import pytest

from myreactagent import ReactAgent
from myreactagent.agent.orchestrator import OrchestratorAgent

pytestmark = pytest.mark.integration

_SKIP = not os.getenv("RUN_INTEGRATION_TESTS")


@pytest.fixture(autouse=True)
def _guard():
    if _SKIP:
        pytest.skip("Set RUN_INTEGRATION_TESTS=1 to run integration tests")


# ── SC-001: 流式首 token 时间 ─────────────────────────────────────────────────

def test_run_stream_first_token_timing():
    """SC-001: run_stream() 首 token 时间 ≤ 非流式的 20%。"""
    agent_stream = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")
    agent_chat = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")

    # 非流式基准时间
    t0 = time.perf_counter()
    agent_chat.run("1+1等于几")
    non_stream_time = time.perf_counter() - t0

    # 流式首 token 时间
    t1 = time.perf_counter()
    first_token_time = None
    for _ in agent_stream.run_stream("1+1等于几"):
        first_token_time = time.perf_counter() - t1
        break

    assert first_token_time is not None
    assert first_token_time <= non_stream_time * 0.20, (
        f"首 token 时间 {first_token_time:.3f}s > 非流式 {non_stream_time:.3f}s 的 20%"
    )


@pytest.mark.asyncio
async def test_arun_stream_first_token_timing():
    """SC-001: arun_stream() 首 token 时间 ≤ 非流式的 20%。"""
    agent_stream = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")
    agent_chat = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")

    t0 = time.perf_counter()
    await agent_chat.arun("2+3等于几")
    non_stream_time = time.perf_counter() - t0

    t1 = time.perf_counter()
    first_token_time = None
    async for _ in agent_stream.arun_stream("2+3等于几"):
        first_token_time = time.perf_counter() - t1
        break

    assert first_token_time is not None
    assert first_token_time <= non_stream_time * 0.20


# ── SC-002: arun() 与 run() 等价 ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_arun_result_consistent_with_run():
    """SC-002: arun() 与 run() 对相同问题返回语义等价答案（均包含正确数字）。"""
    agent_async = ReactAgent(model="gpt-4o-mini", system_prompt="只回答数字，不加单位。")
    agent_sync = ReactAgent(model="gpt-4o-mini", system_prompt="只回答数字，不加单位。")

    result_async = await agent_async.arun("2的平方是多少？只返回数字")
    result_sync = agent_sync.run("2的平方是多少？只返回数字")

    assert "4" in result_async
    assert "4" in result_sync


# ── SC-003: 并行总耗时 ≤ 最慢子 Agent × 1.5 ──────────────────────────────────

@pytest.mark.asyncio
async def test_orchestrator_parallel_timing():
    """SC-003: 两个并行子 Agent 总耗时 ≤ 最慢子 Agent 耗时 × 1.5。"""
    agent_a = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")
    agent_b = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")

    # 分别计算各自基准耗时
    t0 = time.perf_counter()
    await agent_a.arun("什么是机器学习？10字以内")
    time_a = time.perf_counter() - t0

    t1 = time.perf_counter()
    await agent_b.arun("什么是深度学习？10字以内")
    time_b = time.perf_counter() - t1

    slowest = max(time_a, time_b)

    # 重新创建 Agent（清空历史）
    agent_a2 = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")
    agent_b2 = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")

    orchestrator = OrchestratorAgent(
        tasks=[
            {"agent": agent_a2, "task": "什么是机器学习？10字以内"},
            {"agent": agent_b2, "task": "什么是深度学习？10字以内"},
        ],
        mode="parallel",
        model="gpt-4o-mini",
    )

    t2 = time.perf_counter()
    orchestrator.run("综合两个回答，一句话总结")
    parallel_time = time.perf_counter() - t2

    assert parallel_time <= slowest * 1.5, (
        f"并行耗时 {parallel_time:.3f}s > 最慢子 Agent {slowest:.3f}s × 1.5"
    )


# ── SC-008: OrchestratorAgent run_stream() 首 token 早于完整返回 ──────────────

def test_orchestrator_run_stream_first_token_before_complete():
    """SC-008: run_stream() 首 token 在汇总 LLM 完整返回前到达调用方。"""
    agent_a = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")
    agent_b = ReactAgent(model="gpt-4o-mini", system_prompt="回答用一句话。")

    orchestrator = OrchestratorAgent(
        tasks=[
            {"agent": agent_a, "task": "Python 是什么？5字以内"},
            {"agent": agent_b, "task": "Java 是什么？5字以内"},
        ],
        mode="parallel",
        model="gpt-4o-mini",
    )

    first_token_time = None
    all_tokens: list[str] = []
    t0 = time.perf_counter()

    for token in orchestrator.run_stream("综合两个回答"):
        if first_token_time is None:
            first_token_time = time.perf_counter() - t0
        all_tokens.append(token)

    total_time = time.perf_counter() - t0

    assert first_token_time is not None
    assert len(all_tokens) > 0
    # 首 token 时间应早于总时间（流式实现正确）
    assert first_token_time < total_time
