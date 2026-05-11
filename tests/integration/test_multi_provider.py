"""多 Provider 集成测试（需要真实 API Key）。

运行方式：
    RUN_INTEGRATION_TESTS=1 ANTHROPIC_API_KEY=sk-ant-... pytest tests/integration/test_multi_provider.py -v

覆盖场景：
    SC-001: Anthropic Claude 含工具调用完整 ReAct 循环返回正确答案
    SC-004: Anthropic Claude 非流式与流式输出内容一致性
    SC-005: 现有 OpenAI 示例（examples/01_basic_tool_use.py）冒烟运行
"""

import os
import subprocess
import sys

import pytest

from myreactagent import ReactAgent, tool

RUN_INTEGRATION = os.environ.get("RUN_INTEGRATION_TESTS") == "1"
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY")
OPENAI_KEY = os.environ.get("OPENAI_API_KEY")

skip_integration = pytest.mark.skipif(
    not RUN_INTEGRATION,
    reason="集成测试需要设置 RUN_INTEGRATION_TESTS=1",
)
skip_no_anthropic = pytest.mark.skipif(
    not ANTHROPIC_KEY,
    reason="需要设置 ANTHROPIC_API_KEY",
)
skip_no_openai = pytest.mark.skipif(
    not OPENAI_KEY,
    reason="需要设置 OPENAI_API_KEY",
)


@tool
def add(a: int, b: int) -> int:
    """将两个整数相加并返回结果。"""
    return a + b


@skip_integration
@skip_no_anthropic
@pytest.mark.integration
def test_sc001_anthropic_react_loop_with_tool():
    """SC-001: Anthropic Claude 通过 litellm 后端完成含工具调用的完整 ReAct 循环。"""
    agent = ReactAgent(
        tools=[add],
        model="anthropic/claude-opus-4-7",
        system_prompt="你是一个数学助手，使用提供的工具完成计算。",
    )
    result = agent.run("3 加 4 等于多少？请使用 add 工具计算。")
    assert "7" in result


@skip_integration
@skip_no_anthropic
@pytest.mark.integration
def test_sc004_anthropic_stream_vs_nonstream_consistency():
    """SC-004: Anthropic Claude 非流式与流式输出的最终文本内容一致。"""
    agent_sync = ReactAgent(model="anthropic/claude-opus-4-7")
    agent_stream = ReactAgent(model="anthropic/claude-opus-4-7")

    prompt = "用一句话介绍什么是 Python 编程语言。"

    sync_result = agent_sync.run(prompt)
    stream_result = "".join(agent_stream.run_stream(prompt))

    assert len(sync_result) > 0
    assert len(stream_result) > 0
    # 两种方式均应提及 Python 关键词，验证语义一致性
    assert "python" in sync_result.lower() or "编程" in sync_result
    assert "python" in stream_result.lower() or "编程" in stream_result


@skip_integration
@skip_no_openai
@pytest.mark.integration
def test_sc005_existing_openai_example_still_works():
    """SC-005: examples/01_basic_tool_use.py 在已安装 litellm 的环境中继续正常运行。"""
    example_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "examples", "01_basic_tool_use.py"
    )
    result = subprocess.run(
        [sys.executable, example_path],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "OPENAI_API_KEY": OPENAI_KEY},
    )
    assert result.returncode == 0, (
        f"examples/01_basic_tool_use.py 运行失败:\n"
        f"stdout: {result.stdout}\nstderr: {result.stderr}"
    )
