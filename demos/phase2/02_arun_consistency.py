"""
演示 02：arun() 与 run() 等价性（SC-002）

验证点：
  ✓ arun() 对相同问题返回与 run() 语义等价的答案（SC-002）
  ✓ asyncio.gather() 并发多个 arun() 调用，结果互相独立正确
  ✓ 多轮对话：arun() 保持会话历史（与 run() 一致）
  ✓ 带工具调用的 arun() 路径正常执行

运行：
  .venv/bin/python demos/phase2/02_arun_consistency.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from demos._utils import load_env
from demos.phase2._utils2 import (
    make_agent_v2, header, section, step, ok, warn, err, result, divider,
    assert_sc, C, calculate,
)

load_env()


# ── SC-002：arun() 与 run() 语义等价 ─────────────────────────────────────────

async def demo_arun_vs_run():
    """SC-002: arun() 与 run() 对同一问题返回语义等价答案。"""
    section("SC-002  arun() 与 run() 语义等价")

    agent_async, cfg = make_agent_v2(system_prompt="只回答数字，不加任何单位或说明。")
    agent_sync, _    = make_agent_v2(system_prompt="只回答数字，不加任何单位或说明。")
    print(f"  提供商: {cfg['emoji']} {cfg['name']} / {cfg['display_model']}")

    cases = [
        ("2 的平方是多少？", "4"),
        ("3 加 5 等于多少？", "8"),
        ("10 减 3 是多少？",  "7"),
    ]

    all_pass = True
    for prompt, expected in cases:
        step(f"问题: {prompt!r}")

        t0 = time.perf_counter()
        r_sync = agent_sync.run(prompt)
        sync_t = time.perf_counter() - t0

        t1 = time.perf_counter()
        r_async = await agent_async.arun(prompt)
        async_t = time.perf_counter() - t1

        result(f"  run()  ({sync_t:.2f}s)", r_sync.strip())
        result(f"  arun() ({async_t:.2f}s)", r_async.strip())

        sync_ok  = expected in r_sync
        async_ok = expected in r_async
        passed = sync_ok and async_ok
        all_pass = all_pass and passed

        if passed:
            ok(f"  两者均包含正确答案 {expected!r} ✓")
        else:
            items = []
            if not sync_ok:  items.append(f"run() 缺 {expected!r}")
            if not async_ok: items.append(f"arun() 缺 {expected!r}")
            err(f"  {', '.join(items)}")
        divider()

    assert_sc("SC-002", all_pass, "arun() 与 run() 对所有测试问题返回等价答案")


# ── asyncio.gather 并发多个 arun() ────────────────────────────────────────────

async def demo_concurrent_arun():
    """asyncio.gather 并发执行多个独立 arun() 调用，结果互不干扰。"""
    section("asyncio.gather 并发 arun()")

    agents_tasks = [
        (make_agent_v2(system_prompt="只回答数字。")[0], "2 的平方是多少？",  "4"),
        (make_agent_v2(system_prompt="只回答数字。")[0], "3 加 5 等于多少？", "8"),
        (make_agent_v2(system_prompt="只回答数字。")[0], "6 乘以 7 是多少？", "42"),
    ]

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}（3 个 Agent 并发）")

    # 串行基准时间（理论上并发应快很多）
    step("测量串行执行总时间（基准）...")
    serial_times = []
    for agent, prompt, _ in agents_tasks:
        t = time.perf_counter()
        await agent.arun(prompt)
        serial_times.append(time.perf_counter() - t)
    serial_total = sum(serial_times)
    result("串行总耗时", f"{serial_total:.2f}s（平均 {serial_total/len(serial_times):.2f}s/个）")

    # 创建新 Agent 实例用于并发
    concurrent_agents_tasks = [
        (make_agent_v2(system_prompt="只回答数字。")[0], prompt, expected)
        for _, prompt, expected in agents_tasks
    ]

    step("asyncio.gather 并发执行...")
    t0 = time.perf_counter()
    results = await asyncio.gather(
        *[agent.arun(prompt) for agent, prompt, _ in concurrent_agents_tasks],
        return_exceptions=True,
    )
    concurrent_total = time.perf_counter() - t0
    result("并发总耗时", f"{concurrent_total:.2f}s")

    # 验证结果
    all_correct = True
    for i, ((_, prompt, expected), r) in enumerate(zip(concurrent_agents_tasks, results)):
        if isinstance(r, Exception):
            err(f"  Agent {i+1} 异常: {r}")
            all_correct = False
        elif expected in str(r):
            ok(f"  Agent {i+1} ({prompt!r}) → {str(r).strip()!r} ✓")
        else:
            warn(f"  Agent {i+1} 结果 {str(r).strip()!r} 不含预期 {expected!r}")
            all_correct = False

    speedup = serial_total / concurrent_total if concurrent_total > 0 else 1
    result("加速比", f"{speedup:.1f}x（并发比串行快 {speedup:.1f} 倍）")
    assert_sc(
        "concurrent-arun",
        all_correct,
        "3 个并发 arun() 调用结果均正确，历史互不干扰",
    )


# ── arun() 带工具调用 ─────────────────────────────────────────────────────────

async def demo_arun_with_tools():
    """arun() 带工具调用路径：CONTINUE→STOP 循环正常执行。"""
    section("arun() 带工具调用")

    agent, cfg = make_agent_v2(
        tools=[calculate],
        system_prompt="你是计算助手，使用 calculate 工具完成数学题，只返回最终数字。",
    )
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    step("发送需要工具调用的问题...")
    t0 = time.perf_counter()
    try:
        r = await agent.arun("计算 (99 + 1) × 100，只返回数字。")
    except Exception as e:
        err(f"arun() 失败: {e}")
        return
    elapsed = time.perf_counter() - t0

    result(f"arun() 结果 ({elapsed:.2f}s)", r.strip())
    assert_sc(
        "arun-tools",
        "10000" in r,
        "arun() 工具调用路径正确返回 10000",
        f"实际输出: {r.strip()!r}",
    )


# ── arun() 多轮对话（历史保留）────────────────────────────────────────────────

async def demo_arun_multi_turn():
    """arun() 多轮对话：同一 Agent 实例记住历史。"""
    section("arun() 多轮对话历史保留")

    agent, cfg = make_agent_v2(system_prompt="你是友好的助手，记住用户告诉你的信息。")
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    step("第一轮：告知信息...")
    r1 = await agent.arun("我喜欢的编程语言是 Python，记住这个。")
    result("第一轮回答", r1[:80])

    step("第二轮：测试记忆...")
    r2 = await agent.arun("我喜欢的编程语言是什么？")
    result("第二轮回答", r2[:80])

    assert_sc(
        "arun-memory",
        "python" in r2.lower() or "Python" in r2,
        "arun() 多轮对话中正确记住了上下文信息",
        f"第二轮回答: {r2[:80]!r}",
    )


# ── 主入口 ────────────────────────────────────────────────────────────────────

async def _main():
    await demo_arun_vs_run()
    await demo_concurrent_arun()
    await demo_arun_with_tools()
    await demo_arun_multi_turn()


if __name__ == "__main__":
    header("演示 02：arun() 与 run() 等价性（SC-002）")

    try:
        asyncio.run(_main())
        print(f"\n{'='*62}")
        ok("演示 02 全部完成！")
    except RuntimeError as e:
        err(str(e))
        sys.exit(1)
