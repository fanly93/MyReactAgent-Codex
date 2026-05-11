"""
演示 04：OrchestratorAgent 串行模式（上下文传递）

验证点：
  ✓ 串行模式下，前置 Agent 的输出被注入到后续 Agent 的 system_prompt
  ✓ 后续 Agent 明确使用了前置 Agent 的结果（语义验证）
  ✓ 串行执行完成后，子 Agent 的 system_prompt 恢复原始值（无污染）
  ✓ 前置输出超过 2000 字符时被截断并注入（边界验证）

运行：
  .venv/bin/python demos/phase2/04_orchestrator_serial.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from demos._utils import load_env
from demos.phase2._utils2 import (
    make_agent_v2, make_orch, header, section, step, ok, warn, err, result,
    divider, assert_sc, C,
)

load_env()


# ── 串行模式：分析师 → 报告撰写员 ───────────────────────────────────────────

def demo_serial_analyst_writer():
    """串行模式：数据分析师 → 报告撰写员（经典任务依赖场景）。"""
    section("串行模式  分析师 → 报告撰写员")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']} / {cfg['display_model']}")

    original_prompt_b = "你是专业报告撰写员，擅长将技术分析转化为管理层易读的摘要。"

    agent_analyst, _ = make_agent_v2(
        system_prompt="你是数据分析师，用 50 字以内精炼分析给定业务数据。",
    )
    agent_writer, _  = make_agent_v2(
        system_prompt=original_prompt_b,
    )

    orch, _ = make_orch(
        tasks=[
            {
                "agent": agent_analyst,
                "task": "分析：2024年Q4 销售额同比增长 15%，客户留存率 85%，新客户获取成本下降 8%。",
            },
            {
                "agent": agent_writer,
                "task": "基于前述数据分析结果，为 CEO 写一份 80 字以内的季度执行摘要。",
            },
        ],
        mode="serial",
    )

    step("串行执行（分析师先执行，结果传给撰写员）...")
    t0 = time.perf_counter()
    try:
        answer = orch.run("生成完整的季度报告摘要。")
    except Exception as e:
        err(f"Orchestrator 失败: {e}")
        return
    elapsed = time.perf_counter() - t0

    result(f"最终报告 ({elapsed:.2f}s)", answer)

    # 验证报告中包含来自分析师的关键数据
    has_data = any(kw in answer for kw in ["15%", "85%", "8%", "增长", "留存", "成本"])
    assert_sc(
        "serial-context",
        has_data,
        "报告撰写员成功使用了分析师传递的数据（串行上下文传递有效）",
        f"关键数据词出现: {has_data}",
    )

    # 验证子 Agent system_prompt 已恢复
    restored = agent_writer.system_prompt == original_prompt_b
    assert_sc(
        "serial-restore",
        restored,
        "串行执行后 Agent B 的 system_prompt 已恢复原始值",
        f"当前 prompt: {agent_writer.system_prompt!r}",
    )


# ── 串行模式：三阶段流水线 ────────────────────────────────────────────────────

def demo_serial_pipeline():
    """三阶段串行：提取关键词 → 扩写 → 润色（演示多阶段依赖链）。"""
    section("串行模式  三阶段流水线（提取 → 扩写 → 润色）")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    agent_extract, _ = make_agent_v2(
        system_prompt="你是关键词提取专家，从给定文本中提取 3 个最重要的关键词，用逗号分隔，不加其他内容。",
    )
    agent_expand, _  = make_agent_v2(
        system_prompt="你是内容创作者，根据给定关键词写一段 60 字以内的介绍性段落。",
    )
    agent_polish, _  = make_agent_v2(
        system_prompt="你是文字润色师，将给定段落改写得更加优美流畅，保持原意，控制在 70 字以内。",
    )

    orch, _ = make_orch(
        tasks=[
            {
                "agent": agent_extract,
                "task": "从这段描述中提取关键词：'人工智能正在深刻改变各行各业，从医疗诊断到自动驾驶，从智能客服到科学研究，AI 的应用无处不在。'",
            },
            {
                "agent": agent_expand,
                "task": "基于前置任务提取的关键词，写一段介绍性段落。",
            },
            {
                "agent": agent_polish,
                "task": "对前置任务生成的段落进行润色和优化。",
            },
        ],
        mode="serial",
    )

    step("三阶段串行流水线执行...")
    t0 = time.perf_counter()
    try:
        answer = orch.run("输出最终润色后的段落。")
    except Exception as e:
        err(f"Orchestrator 失败: {e}")
        return
    elapsed = time.perf_counter() - t0

    result(f"最终输出 ({elapsed:.2f}s)", answer)
    ok("三阶段串行流水线执行完成 ✓")


# ── 串行模式：前置输出超长截断 ────────────────────────────────────────────────

def demo_serial_truncation():
    """前置 Agent 输出较长时，验证注入内容被正确截断后仍可使用。"""
    section("串行模式  前置输出截断边界验证")

    from myreactagent.agent.orchestrator import OrchestratorAgent

    # 直接测试 _build_prior_injection 静态方法
    step("测试 _build_prior_injection() 截断逻辑...")

    short_output = "这是一段简短的分析结果：增长 15%。"
    short_injection = OrchestratorAgent._build_prior_injection(short_output)
    assert short_injection is not None, "短文本应生成注入内容"
    assert "15%" in short_injection, "短文本注入应包含原内容"
    ok(f"短文本（{len(short_output)} 字符）注入正常 ✓")

    long_output = "分析结果" + ("详细数据：各项指标均有改善。" * 200)  # 约 5600 字符
    long_injection = OrchestratorAgent._build_prior_injection(long_output)
    assert long_injection is not None
    assert "已截断" in long_injection, "超长文本应包含截断标记"
    assert len(long_injection) < len(long_output), "注入内容应短于原始内容"
    ok(f"超长文本（{len(long_output)} 字符）已截断到 {len(long_injection)} 字符，包含截断标记 ✓")

    result("截断注入预览", long_injection[:100] + "...")

    assert_sc(
        "truncation",
        "已截断" in long_injection and len(long_injection) < 2200,
        f"超长输出（{len(long_output)} 字符）被截断至约 2000 字符并标注",
        f"截断后: {len(long_injection)} 字符",
    )


# ── 串行 vs 并行对比 ──────────────────────────────────────────────────────────

def demo_serial_vs_parallel_timing():
    """对比串行与并行两种模式的耗时差异。"""
    section("串行 vs 并行  耗时对比")

    cfg = make_agent_v2()[1]
    print(f"  提供商: {cfg['emoji']} {cfg['name']}")

    def _make_agents():
        a, _ = make_agent_v2(system_prompt="用一句话回答。")
        b, _ = make_agent_v2(system_prompt="用一句话回答。")
        return a, b

    tasks_def = [
        {"task": "什么是 Python？5 字以内。"},
        {"task": "什么是 Java？5 字以内。"},
    ]

    # 并行
    step("并行模式执行...")
    a1, b1 = _make_agents()
    orch_p, _ = make_orch(
        tasks=[{"agent": a1, **tasks_def[0]}, {"agent": b1, **tasks_def[1]}],
        mode="parallel",
    )
    t0 = time.perf_counter()
    try:
        orch_p.run("综合两个答案。")
    except Exception as e:
        warn(f"并行失败: {e}")
    parallel_t = time.perf_counter() - t0

    # 串行
    step("串行模式执行...")
    a2, b2 = _make_agents()
    orch_s, _ = make_orch(
        tasks=[{"agent": a2, **tasks_def[0]}, {"agent": b2, **tasks_def[1]}],
        mode="serial",
    )
    t1 = time.perf_counter()
    try:
        orch_s.run("综合两个答案。")
    except Exception as e:
        warn(f"串行失败: {e}")
    serial_t = time.perf_counter() - t1

    result("并行模式耗时", f"{parallel_t:.2f}s")
    result("串行模式耗时", f"{serial_t:.2f}s")
    if serial_t > 0:
        result("串行/并行比值", f"{serial_t/parallel_t:.1f}x（串行较慢）")
    ok("串行/并行模式耗时对比完成 ✓")


# ── 主入口 ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    header("演示 04：OrchestratorAgent 串行模式")

    try:
        demo_serial_analyst_writer()
        demo_serial_pipeline()
        demo_serial_truncation()
        demo_serial_vs_parallel_timing()

        print(f"\n{'='*62}")
        ok("演示 04 全部完成！")
    except RuntimeError as e:
        err(str(e))
        sys.exit(1)
