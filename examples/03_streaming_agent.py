"""Phase 2 完成标志之一：演示同步和异步流式输出（run_stream / arun_stream）。

运行方式:
    python examples/03_streaming_agent.py

需要环境变量:
    OPENAI_API_KEY=<your-key>
"""
import asyncio
import time

from myreactagent import ReactAgent
from myreactagent.tools.base import BaseTool
from myreactagent.schemas.tools import ToolResult


class WordCountTool(BaseTool):
    name = "word_count"
    description = "统计文本中的词数"

    @property
    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要统计的文本"}},
            "required": ["text"],
        }

    def execute(self, args: dict) -> ToolResult:
        count = len(args["text"].split())
        return ToolResult(
            tool_call_id="",
            success=True,
            content=f"该文本共有 {count} 个词。",
        )


def demo_sync_stream():
    """场景一：同步流式输出（run_stream）。"""
    print("\n" + "=" * 50)
    print("场景一：同步流式输出 (run_stream)")
    print("=" * 50)

    agent = ReactAgent(
        model="gpt-4o-mini",
        system_prompt="你是一个简洁的助手，用中文回答。",
    )

    print("\n问题：用50字介绍Python\n答案：", end="", flush=True)
    start = time.time()
    first_token_time = None

    for i, token in enumerate(agent.run_stream("用50字介绍Python")):
        if i == 0:
            first_token_time = time.time() - start
        print(token, end="", flush=True)

    total_time = time.time() - start
    print(f"\n\n✓ 首 token 时间: {first_token_time:.3f}s | 总耗时: {total_time:.3f}s")


async def demo_async_stream():
    """场景二：异步流式输出（arun_stream）。"""
    print("\n" + "=" * 50)
    print("场景二：异步流式输出 (arun_stream)")
    print("=" * 50)

    agent = ReactAgent(
        model="gpt-4o-mini",
        system_prompt="你是一个简洁的助手，用中文回答。",
    )

    print("\n问题：asyncio 的核心优势是什么？（30字以内）\n答案：", end="", flush=True)
    start = time.time()
    first_token_time = None
    i = 0

    async for token in agent.arun_stream("asyncio 的核心优势是什么？30字以内"):
        if i == 0:
            first_token_time = time.time() - start
        print(token, end="", flush=True)
        i += 1

    total_time = time.time() - start
    print(f"\n\n✓ 首 token 时间: {first_token_time:.3f}s | 总耗时: {total_time:.3f}s")


async def demo_async_stream_with_tool():
    """场景三：异步流式 + 工具调用（工具调用期间不 yield）。"""
    print("\n" + "=" * 50)
    print("场景三：arun_stream + 工具调用（工具期间不 yield）")
    print("=" * 50)

    agent = ReactAgent(
        tools=[WordCountTool()],
        model="gpt-4o-mini",
        system_prompt="你是一个助手，可以使用 word_count 工具统计词数。",
    )

    print("\n问题：统计"Hello World Python"的词数并告知结果\n答案：", end="", flush=True)
    async for token in agent.arun_stream('统计"Hello World Python"的词数并告知结果'):
        print(token, end="", flush=True)
    print()


async def main():
    demo_sync_stream()
    await demo_async_stream()
    await demo_async_stream_with_tool()
    print("\n✅ Phase 2 US1 验收通过：run_stream / arun_stream 均可实时逐字输出")


if __name__ == "__main__":
    asyncio.run(main())
