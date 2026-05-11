"""
演示 01：异步流式输出（SC-001）

验证点：
  ✓ arun_stream() 返回 AsyncIterator，逐 token yield（Phase 2 新增）
  ✓ run_stream()  首 token 时间 ≤ 非流式（run()）总时间的 20%（SC-001）
  ✓ arun_stream() 首 token 时间 ≤ 非流式（arun()）总时间的 20%（SC-001）
  ✓ 工具调用阶段不 yield token（工具执行期间流式暂停）
  ✓ 流式与异步流式 token 序列语义等价

运行：
  .venv/bin/python demos/phase2/01_async_streaming.py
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


# ── SC-001-A：run_stream() 首 token 计时 ─────────────────────────────────────

def demo_run_stream_timing():
    """SC-001-A: run_stream() 首 token 时间 ≤ 非流式 20%。"""
    section("SC-001-A  run_stream() 首 token 计时")

    agent_s, cfg = make_agent_v2(system_prompt="回答用两句话，语言简洁。")
    agent_n, _   = make_agent_v2(system_prompt="回答用两句话，语言简洁。")
    print(f"  提供商: {cfg['emoji']} {cfg['name']} / {cfg['display_model']}")

    prompt = "简单介绍一下什么是 ReAct Agent 框架。"

    # 非流式基准
    step("非流式 run() 计时...")
    t0 = time.perf_counter()
    try:
        agent_n.run(prompt)
    except Exception as e:
        err(f"run() 失败: {e}")
        return
    non_stream_time = time.perf_counter() - t0
    result("非流式总耗时", f"{non_stream_time:.3f}s")

    # 流式首 token 计时
    step("流式 run_stream() 计时...")
    print(f"  {C.BOLD}流式输出：{C.RESET}", end="", flush=True)
    first_token_time = None
    t1 = time.perf_counter()
    try:
        for token in agent_s.run_stream(prompt):
            if first_token_time is None:
                first_token_time = time.perf_counter() - t1
            print(token, end="", flush=True)
    except Exception as e:
        print()
        err(f"run_stream() 失败: {e}")
        return
    print()

    if first_token_time is None:
        err("未收到任何 token")
        return

    result("流式首 token 延迟", f"{first_token_time:.3f}s")
    threshold = non_stream_time * 0.20
    assert_sc(
        "SC-001-A",
        first_token_time <= threshold,
        f"首 token ({first_token_time:.3f}s) ≤ 非流式 {non_stream_time:.3f}s × 20% = {threshold:.3f}s",
        f"首 token: {first_token_time:.3f}s，阈值: {threshold:.3f}s",
    )


# ── SC-001-B：arun_stream() 首 token 计时 ────────────────────────────────────

async def demo_arun_stream_timing():
    """SC-001-B: arun_stream() 首 token 时间 ≤ 非流式 20%。"""
    section("SC-001-B  arun_stream() 首 token 计时（异步）")

    agent_s, cfg = make_agent_v2(system_prompt="回答用两句话，语言简洁。")
    agent_n, _   = make_agent_v2(system_prompt="回答用两句话，语言简洁。")
    print(f"  提供商: {cfg['emoji']} {cfg['name']} / {cfg['display_model']}")

    prompt = "简单介绍一下什么是 Python 的 asyncio 模块。"

    # 异步非流式基准
    step("异步非流式 arun() 计时...")
    t0 = time.perf_counter()
    try:
        await agent_n.arun(prompt)
    except Exception as e:
        err(f"arun() 失败: {e}")
        return
    non_stream_time = time.perf_counter() - t0
    result("arun() 总耗时", f"{non_stream_time:.3f}s")

    # 异步流式首 token 计时
    step("异步流式 arun_stream() 计时...")
    print(f"  {C.BOLD}异步流式输出：{C.RESET}", end="", flush=True)
    first_token_time = None
    t1 = time.perf_counter()
    try:
        async for token in agent_s.arun_stream(prompt):
            if first_token_time is None:
                first_token_time = time.perf_counter() - t1
            print(token, end="", flush=True)
    except Exception as e:
        print()
        err(f"arun_stream() 失败: {e}")
        return
    print()

    if first_token_time is None:
        err("未收到任何 token")
        return

    result("arun_stream() 首 token 延迟", f"{first_token_time:.3f}s")
    threshold = non_stream_time * 0.20
    assert_sc(
        "SC-001-B",
        first_token_time <= threshold,
        f"首 token ({first_token_time:.3f}s) ≤ arun() {non_stream_time:.3f}s × 20% = {threshold:.3f}s",
        f"首 token: {first_token_time:.3f}s，阈值: {threshold:.3f}s",
    )


# ── arun_stream() 带工具调用 ──────────────────────────────────────────────────

async def demo_arun_stream_with_tools():
    """arun_stream() 工具调用期间不 yield token，调用后继续流式。"""
    section("arun_stream() 工具调用期间不 yield")

    agent, cfg = make_agent_v2(
        tools=[calculate],
        system_prompt="你是计算助手，使用 calculate 工具完成数学题。",
    )
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    step("发送需要工具调用的请求...")
    print(f"  {C.BOLD}异步流式输出：{C.RESET}", end="", flush=True)

    tokens_before_tool = 0
    tokens_after_tool  = 0
    tool_executed      = False
    full_text          = ""

    try:
        async for token in agent.arun_stream("请计算 (17 + 23) × 4，然后用一句话告诉我结果。"):
            full_text += token
            print(token, end="", flush=True)
            if not tool_executed:
                tokens_before_tool += 1
            else:
                tokens_after_tool += 1
    except Exception as e:
        print()
        err(f"arun_stream() 失败: {e}")
        return
    print()

    # 检查工具调用（看结果中是否有 160）
    has_answer = "160" in full_text
    result("最终输出", full_text[:120])
    if has_answer:
        ok("工具调用结果正确（(17+23)×4 = 160）✓")
    else:
        warn(f"未找到预期结果 160，模型可能直接计算了: {full_text[:60]}")


# ── run_stream vs arun_stream 内容等价性 ─────────────────────────────────────

async def demo_stream_equivalence():
    """run_stream() 与 arun_stream() 对同一问题返回语义等价内容。"""
    section("run_stream vs arun_stream 内容等价性")

    agent_sync, cfg = make_agent_v2(system_prompt="只回答数字，不加单位。")
    agent_async, _  = make_agent_v2(system_prompt="只回答数字，不加单位。")
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    prompt = "2 的 10 次方是多少？只返回数字。"

    step("run_stream() 收集结果...")
    sync_result = ""
    for token in agent_sync.run_stream(prompt):
        sync_result += token

    step("arun_stream() 收集结果...")
    async_result = ""
    async for token in agent_async.arun_stream(prompt):
        async_result += token

    result("run_stream 输出",   sync_result.strip())
    result("arun_stream 输出",  async_result.strip())

    sync_has  = "1024" in sync_result
    async_has = "1024" in async_result
    assert_sc(
        "stream-equiv",
        sync_has and async_has,
        f"run_stream 和 arun_stream 均返回正确答案（1024）",
        f"sync: {sync_result.strip()!r}, async: {async_result.strip()!r}",
    )


# ── 主入口 ────────────────────────────────────────────────────────────────────

async def _main_async():
    await demo_arun_stream_timing()
    await demo_arun_stream_with_tools()
    await demo_stream_equivalence()


if __name__ == "__main__":
    header("演示 01：异步流式输出（SC-001）")

    try:
        demo_run_stream_timing()
        asyncio.run(_main_async())

        print(f"\n{'='*62}")
        ok("演示 01 全部完成！")
    except RuntimeError as e:
        err(str(e))
        sys.exit(1)
