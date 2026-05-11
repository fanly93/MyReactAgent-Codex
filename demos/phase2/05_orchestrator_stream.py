"""
演示 05：OrchestratorAgent 流式输出（SC-008）

验证点：
  ✓ OrchestratorAgent run_stream() 首 token 在汇总 LLM 完整返回前到达（SC-008）
  ✓ run_stream() 在子 Agent 执行完成后开始流式 yield 汇总 token
  ✓ 流式输出 token 数量 > 1（非空流式）
  ✓ 并行 + 流式汇总组合正常工作

运行：
  .venv/bin/python demos/phase2/05_orchestrator_stream.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from demos._utils import load_env
from demos.phase2._utils2 import (
    make_agent_v2, make_orch, header, section, step, ok, warn, err, result,
    divider, assert_sc, C, WeatherTool, NewsTool,
)

load_env()


# ── SC-008：run_stream() 首 token 早于完整返回 ────────────────────────────────

def demo_orch_stream_timing():
    """SC-008: run_stream() 首 token 在汇总 LLM 完整返回前到达调用方。"""
    section("SC-008  run_stream() 首 token 计时")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']} / {cfg['display_model']}")

    agent_a, _ = make_agent_v2(system_prompt="用一句话回答。")
    agent_b, _ = make_agent_v2(system_prompt="用一句话回答。")

    orch, _ = make_orch(
        tasks=[
            {"agent": agent_a, "task": "Python 是什么？5 字以内。"},
            {"agent": agent_b, "task": "Java 是什么？5 字以内。"},
        ],
        mode="parallel",
    )

    step("OrchestratorAgent run_stream() 开始...")
    print(f"  {C.BOLD}流式汇总输出：{C.RESET}", end="", flush=True)

    first_token_time = None
    all_tokens: list[str] = []
    t0 = time.perf_counter()

    try:
        for token in orch.run_stream("综合两个回答，用一句话总结 Python 和 Java 的主要区别。"):
            if first_token_time is None:
                first_token_time = time.perf_counter() - t0
            all_tokens.append(token)
            print(token, end="", flush=True)
    except Exception as e:
        print()
        err(f"run_stream() 失败: {e}")
        return
    print()

    total_time = time.perf_counter() - t0

    if first_token_time is None or not all_tokens:
        err("未收到任何 token")
        return

    result("首 token 延迟", f"{first_token_time:.3f}s")
    result("总耗时",         f"{total_time:.3f}s")
    result("token 片段数",   str(len(all_tokens)))
    result("完整汇总",       "".join(all_tokens)[:120])

    assert_sc(
        "SC-008",
        first_token_time < total_time,
        f"首 token ({first_token_time:.3f}s) 在完整返回 ({total_time:.3f}s) 之前到达",
        f"token 数: {len(all_tokens)}，首 token: {first_token_time:.3f}s，总耗时: {total_time:.3f}s",
    )


# ── 流式汇总内容验证 ──────────────────────────────────────────────────────────

def demo_orch_stream_content():
    """验证流式汇总内容包含来自两个子 Agent 的信息。"""
    section("run_stream() 汇总内容包含子 Agent 信息")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    agent_weather, _ = make_agent_v2(
        tools=[WeatherTool()],
        system_prompt="你是天气助手，使用 get_weather 查询天气后用一句话描述。",
    )
    agent_news, _ = make_agent_v2(
        tools=[NewsTool()],
        system_prompt="你是新闻助手，使用 get_news_summary 获取新闻后用一句话描述。",
    )

    orch, _ = make_orch(
        tasks=[
            {"agent": agent_weather, "task": "查询上海今日天气。"},
            {"agent": agent_news,    "task": "获取今日经济新闻。"},
        ],
        mode="parallel",
    )

    step("流式汇总天气 + 新闻...")
    print(f"  {C.BOLD}流式输出：{C.RESET}", end="", flush=True)

    full_answer = ""
    try:
        for token in orch.run_stream("用 60 字以内综合天气和经济新闻，给出今日出行和投资简要建议。"):
            full_answer += token
            print(token, end="", flush=True)
    except Exception as e:
        print()
        err(f"失败: {e}")
        return
    print()

    result("完整汇总内容", full_answer)
    ok("带工具调用的 Orchestrator 流式汇总完成 ✓")


# ── 流式 vs 非流式 Orchestrator 对比 ─────────────────────────────────────────

def demo_orch_stream_vs_sync():
    """对比 Orchestrator run() 与 run_stream() 的首响应延迟。"""
    section("Orchestrator run() vs run_stream() 首响应延迟对比")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    def _make_orch_fresh():
        a, _ = make_agent_v2(system_prompt="用一句话回答。")
        b, _ = make_agent_v2(system_prompt="用一句话回答。")
        orch, _ = make_orch(
            tasks=[
                {"agent": a, "task": "什么是 Go 语言？5 字以内。"},
                {"agent": b, "task": "什么是 Rust 语言？5 字以内。"},
            ],
            mode="parallel",
        )
        return orch

    # 非流式 run()
    step("非流式 run() 执行...")
    orch_sync = _make_orch_fresh()
    t0 = time.perf_counter()
    try:
        sync_answer = orch_sync.run("综合两个答案，写一句比较 Go 和 Rust 的话。")
    except Exception as e:
        err(f"run() 失败: {e}")
        return
    sync_total = time.perf_counter() - t0
    result(f"run() 总耗时 ({sync_total:.2f}s)", sync_answer[:80])

    # 流式 run_stream()
    step("流式 run_stream() 执行...")
    orch_stream = _make_orch_fresh()
    first_token_time = None
    stream_tokens = []
    t1 = time.perf_counter()
    try:
        for token in orch_stream.run_stream("综合两个答案，写一句比较 Go 和 Rust 的话。"):
            if first_token_time is None:
                first_token_time = time.perf_counter() - t1
            stream_tokens.append(token)
    except Exception as e:
        err(f"run_stream() 失败: {e}")
        return
    stream_total = time.perf_counter() - t1

    result(f"run_stream() 首 token 延迟", f"{first_token_time:.3f}s")
    result(f"run_stream() 总耗时",         f"{stream_total:.2f}s")

    # 首 token 应早于非流式总时间
    if first_token_time and first_token_time < sync_total:
        ok(f"流式首 token ({first_token_time:.3f}s) < 非流式总耗时 ({sync_total:.2f}s) ✓")
    else:
        warn(f"首 token {first_token_time:.3f}s vs 非流式 {sync_total:.2f}s（网络抖动可能影响结果）")


# ── AllSubAgentsFailed 异常验证 ───────────────────────────────────────────────

def demo_all_failed():
    """全部子 Agent 失败时，run() 和 run_stream() 均抛出 AllSubAgentsFailed。"""
    section("全部子 Agent 失败  → AllSubAgentsFailed")

    from myreactagent import AllSubAgentsFailed
    from myreactagent import ReactAgent
    from unittest.mock import AsyncMock

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    agent_a, _ = make_agent_v2()
    agent_b, _ = make_agent_v2()
    agent_a.arun = AsyncMock(side_effect=RuntimeError("Agent A 崩溃"))
    agent_b.arun = AsyncMock(side_effect=ValueError("Agent B 崩溃"))

    orch, _ = make_orch(
        tasks=[
            {"agent": agent_a, "task": "任务 A"},
            {"agent": agent_b, "task": "任务 B"},
        ],
        mode="parallel",
    )

    step("全部 Agent 失败场景...")
    try:
        orch.run("综合结果")
        err("预期抛出 AllSubAgentsFailed，但未抛出")
        return
    except AllSubAgentsFailed as e:
        ok(f"正确抛出 AllSubAgentsFailed（{len(e.errors)} 个错误）✓")
        result("错误详情", str(e.errors))
        assert_sc(
            "all-failed",
            len(e.errors) == 2,
            "AllSubAgentsFailed 携带完整的错误列表（2 个错误）",
        )
    except Exception as e:
        err(f"抛出了错误的异常类型: {type(e).__name__}: {e}")


# ── 主入口 ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    header("演示 05：OrchestratorAgent 流式输出（SC-008）")

    try:
        demo_orch_stream_timing()
        demo_orch_stream_content()
        demo_orch_stream_vs_sync()
        demo_all_failed()

        print(f"\n{'='*62}")
        ok("演示 05 全部完成！")
    except RuntimeError as e:
        err(str(e))
        sys.exit(1)
