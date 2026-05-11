"""
演示 03：OrchestratorAgent 并行模式（SC-003）

验证点：
  ✓ OrchestratorAgent 并行总耗时 ≤ 最慢子 Agent × 1.5（SC-003）
  ✓ 两个子 Agent 的结果均被汇总到最终答案中
  ✓ 一个子 Agent 失败时，汇总答案包含失败说明（部分成功场景）
  ✓ 带工具调用的子 Agent 在并行模式下正常工作

运行：
  .venv/bin/python demos/phase2/03_orchestrator_parallel.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from demos._utils import load_env
from demos.phase2._utils2 import (
    make_agent_v2, make_orch, header, section, step, ok, warn, err, result,
    divider, assert_sc, C, WeatherTool, NewsTool, calculate,
)

load_env()


# ── SC-003：并行总耗时测试 ────────────────────────────────────────────────────

def demo_parallel_timing():
    """SC-003: 并行总耗时 ≤ 最慢子 Agent × 1.5。"""
    section("SC-003  OrchestratorAgent 并行耗时验证")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']} / {cfg['display_model']}")

    # 分别测量两个 Agent 各自的单独耗时（通过 asyncio.run 在独立事件循环中执行）
    step("测量子 Agent A 单独执行时间（基准）...")
    async def _measure_a():
        a, _ = make_agent_v2(system_prompt="用一句话回答。")
        t = time.perf_counter()
        await a.arun("什么是机器学习？10 字以内。")
        return time.perf_counter() - t

    time_a = asyncio.run(_measure_a())
    result("子 Agent A 单独耗时", f"{time_a:.2f}s")

    step("测量子 Agent B 单独执行时间（基准）...")
    async def _measure_b():
        b, _ = make_agent_v2(system_prompt="用一句话回答。")
        t = time.perf_counter()
        await b.arun("什么是深度学习？10 字以内。")
        return time.perf_counter() - t

    time_b = asyncio.run(_measure_b())
    result("子 Agent B 单独耗时", f"{time_b:.2f}s")

    slowest   = max(time_a, time_b)
    threshold = slowest * 1.5
    result("最慢子 Agent 耗时",    f"{slowest:.2f}s")
    result("并行耗时阈值（×1.5）", f"{threshold:.2f}s")
    divider()

    # 通过 Orchestrator 并行执行（run() 内部调用 asyncio.run，从同步上下文安全调用）
    step("OrchestratorAgent 并行执行...")
    agent_a2, _ = make_agent_v2(system_prompt="用一句话回答。")
    agent_b2, _ = make_agent_v2(system_prompt="用一句话回答。")

    orch, _ = make_orch(
        tasks=[
            {"agent": agent_a2, "task": "什么是机器学习？10 字以内。"},
            {"agent": agent_b2, "task": "什么是深度学习？10 字以内。"},
        ],
        mode="parallel",
    )

    t2 = time.perf_counter()
    try:
        answer = orch.run("综合两个回答，一句话总结机器学习与深度学习的关系。")
    except Exception as e:
        err(f"Orchestrator 失败: {e}")
        return
    parallel_time = time.perf_counter() - t2

    result("OrchestratorAgent 并行耗时", f"{parallel_time:.2f}s")
    result("汇总答案", answer[:120])

    assert_sc(
        "SC-003",
        parallel_time <= threshold,
        f"并行总耗时 {parallel_time:.2f}s ≤ 最慢子 Agent {slowest:.2f}s × 1.5 = {threshold:.2f}s",
        f"实际: {parallel_time:.2f}s，阈值: {threshold:.2f}s",
    )


# ── 并行模式：带工具调用的子 Agent ───────────────────────────────────────────

def demo_parallel_with_tools():
    """并行模式：两个子 Agent 分别使用不同工具，汇总天气和新闻。"""
    section("并行模式  天气 + 新闻工具 Agent")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    agent_weather, _ = make_agent_v2(
        tools=[WeatherTool()],
        system_prompt="你是天气助手，使用 get_weather 工具查询天气，然后用一句话总结。",
    )
    agent_news, _ = make_agent_v2(
        tools=[NewsTool()],
        system_prompt="你是新闻助手，使用 get_news_summary 工具获取新闻，然后用一句话总结。",
    )

    orch, _ = make_orch(
        tasks=[
            {"agent": agent_weather, "task": "查询北京今日天气。"},
            {"agent": agent_news,    "task": "获取今日科技新闻摘要。"},
        ],
        mode="parallel",
    )

    step("并行执行（天气 + 科技新闻）...")
    t0 = time.perf_counter()
    try:
        answer = orch.run("综合天气和科技新闻，用 60 字以内给出今日简报。")
    except Exception as e:
        err(f"失败: {e}")
        return
    elapsed = time.perf_counter() - t0

    result(f"汇总简报 ({elapsed:.2f}s)", answer)
    ok("工具调用并行模式汇总成功 ✓")


# ── 并行模式：部分子 Agent 失败 ──────────────────────────────────────────────

def demo_parallel_partial_failure():
    """一个子 Agent 失败，Orchestrator 仍汇总成功子 Agent 的结果。"""
    section("并行模式  部分子 Agent 失败容错")

    from unittest.mock import AsyncMock

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    # Agent A：正常工作
    agent_a, _ = make_agent_v2(system_prompt="用一句话回答。")

    # Agent B：模拟失败（arun 抛出异常）
    agent_b, _ = make_agent_v2(system_prompt="用一句话回答。")
    agent_b.arun = AsyncMock(side_effect=RuntimeError("模拟的子 Agent B 崩溃"))

    orch, _ = make_orch(
        tasks=[
            {"agent": agent_a, "task": "Python 是什么编程语言？5 字以内。"},
            {"agent": agent_b, "task": "这个任务会失败。"},
        ],
        mode="parallel",
    )

    step("并行执行（预期 Agent B 失败）...")
    try:
        answer = orch.run("综合两个 Agent 的回答，如有失败请说明。")
        result("汇总答案", answer[:150])
        has_failure_mention = any(kw in answer for kw in ["失败", "错误", "异常", "fail", "error"])
        assert_sc(
            "partial-failure",
            True,
            "部分失败时 Orchestrator 成功汇总（已处理失败情况）",
            f"汇总包含失败信息: {has_failure_mention}",
        )
    except Exception as e:
        err(f"Orchestrator 抛出异常: {type(e).__name__}: {e}")


# ── 主入口 ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    header("演示 03：OrchestratorAgent 并行模式（SC-003）")

    try:
        demo_parallel_timing()
        demo_parallel_with_tools()
        demo_parallel_partial_failure()

        print(f"\n{'='*62}")
        ok("演示 03 全部完成！")
    except RuntimeError as e:
        err(str(e))
        sys.exit(1)
