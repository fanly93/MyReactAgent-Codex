"""OrchestratorAgent：多 Agent 任务编排层。

支持并行模式（asyncio.gather）和串行模式（system_prompt 注入上下文传递）。
"""
from __future__ import annotations

import asyncio
import queue
import threading
import uuid
from typing import Iterator, Literal

from myreactagent.exceptions import AllSubAgentsFailed, OrchestratorDepthError
from myreactagent.llm.client import LLMClient
from myreactagent.callbacks.base import BaseCallbackHandler
from myreactagent.schemas.messages import Message
from myreactagent.schemas.subtask import SubTaskResult

_MAX_PRIOR_CHARS = 2000  # spec Edge Cases：前置任务结果最大注入字符数


class OrchestratorAgent:
    """多 Agent 任务编排器：将子任务分发给多个 ReactAgent 并行或串行执行，汇总结果。"""

    def __init__(
        self,
        tasks: list[dict],
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        system_prompt: str | None = None,
        mode: Literal["parallel", "serial"] = "parallel",
        timeout: float = 60.0,
        callbacks: list[BaseCallbackHandler] | None = None,
        _depth: int = 0,
        max_depth: int = 3,
    ) -> None:
        if _depth >= max_depth:
            raise OrchestratorDepthError(_depth, max_depth)

        for i, t in enumerate(tasks):
            if "agent" not in t or "task" not in t:
                raise ValueError(
                    f"tasks[{i}] must contain 'agent' and 'task' keys, got: {list(t.keys())}"
                )

        self.tasks = tasks
        self.mode = mode
        self.timeout = timeout
        self._depth = _depth
        self.max_depth = max_depth
        self._llm = LLMClient(model=model, base_url=base_url, api_key=api_key)
        self._system_prompt = system_prompt

    # ── 辅助函数 ──────────────────────────────────────────────────────────────

    @staticmethod
    def _build_summary_context(results: list[SubTaskResult]) -> str:
        """将子任务结果列表格式化为汇总 LLM 的上下文字符串。"""
        lines: list[str] = []
        for i, r in enumerate(results, 1):
            if r.success:
                lines.append(f"子任务 {i}（{r.task}）\n结果：{r.output}")
            else:
                lines.append(f"子任务 {i}（{r.task}）\n执行失败：{r.error}")
        return "\n\n".join(lines)

    @staticmethod
    def _build_prior_injection(prior_output: str | None) -> str | None:
        """构建前置任务输出注入字符串，超 2000 字符截断。"""
        if prior_output is None:
            return None
        truncated = prior_output[:_MAX_PRIOR_CHARS]
        if len(prior_output) > _MAX_PRIOR_CHARS:
            truncated += "...[已截断]"
        return f"\n\n## 前置任务结果\n{truncated}"

    # ── 并行执行核心 ──────────────────────────────────────────────────────────

    async def _run_sub_agent(
        self, agent, task: str, agent_id: str
    ) -> SubTaskResult:
        """运行单个子 Agent，超时或异常时返回 success=False 的结果。"""
        try:
            output = await asyncio.wait_for(agent.arun(task), timeout=self.timeout)
            return SubTaskResult(agent_id=agent_id, task=task, output=output, success=True)
        except asyncio.TimeoutError:
            return SubTaskResult(
                agent_id=agent_id,
                task=task,
                success=False,
                error=f"Timeout after {self.timeout}s",
            )
        except Exception as e:
            return SubTaskResult(
                agent_id=agent_id,
                task=task,
                success=False,
                error=f"{type(e).__name__}: {e}",
            )

    async def _run_parallel_async(self) -> list[SubTaskResult]:
        """并行执行所有子 Agent，返回结果列表（保持任务顺序）。"""
        coros = [
            self._run_sub_agent(
                t["agent"],
                t["task"],
                agent_id=t.get("agent_id") or f"agent-{i}",
            )
            for i, t in enumerate(self.tasks)
        ]
        raw = await asyncio.gather(*coros, return_exceptions=True)
        results: list[SubTaskResult] = []
        for i, r in enumerate(raw):
            if isinstance(r, SubTaskResult):
                results.append(r)
            else:
                # BaseException（如 CancelledError）逸出了 _run_sub_agent 的 except Exception
                agent_id = self.tasks[i].get("agent_id") or f"agent-{i}"
                results.append(SubTaskResult(
                    agent_id=agent_id,
                    task=self.tasks[i]["task"],
                    success=False,
                    error=f"{type(r).__name__}: {r}",
                ))
        return results

    # ── 串行执行 ──────────────────────────────────────────────────────────────

    async def _run_serial_async(self) -> list[SubTaskResult]:
        """串行执行所有子 Agent，将前置结果注入后续 Agent 的 system_prompt。"""
        results: list[SubTaskResult] = []
        prior_output: str | None = None

        for i, t in enumerate(self.tasks):
            agent = t["agent"]
            task = t["task"]
            agent_id = t.get("agent_id") or f"agent-{i}"

            prior_injection = self._build_prior_injection(prior_output)

            if prior_injection:
                original_prompt = agent.system_prompt or ""
                new_prompt = original_prompt + prior_injection
                with agent._set_system_prompt_temporarily(new_prompt):
                    result = await self._run_sub_agent(agent, task, agent_id)
            else:
                result = await self._run_sub_agent(agent, task, agent_id)

            results.append(result)
            prior_output = result.output if result.success else None

        return results

    # ── 汇总层 ────────────────────────────────────────────────────────────────

    async def _collect_sub_results(self) -> list[SubTaskResult]:
        """根据 mode 执行子任务并返回结果。"""
        if self.mode == "serial":
            return await self._run_serial_async()
        return await self._run_parallel_async()

    async def _summarize(
        self, results: list[SubTaskResult], summary_prompt: str
    ) -> str:
        """调用汇总 LLM 生成最终答案。"""
        context = self._build_summary_context(results)
        messages = [
            Message(role="user", content=f"{context}\n\n---\n{summary_prompt}"),
        ]
        if self._system_prompt:
            messages.insert(0, Message(role="system", content=self._system_prompt))
        response = await self._llm.achat(messages)
        return response.choices[0].message.content or ""

    async def _summarize_stream(
        self, results: list[SubTaskResult], summary_prompt: str
    ):
        """流式调用汇总 LLM，逐 token yield。"""
        context = self._build_summary_context(results)
        messages = [
            Message(role="user", content=f"{context}\n\n---\n{summary_prompt}"),
        ]
        if self._system_prompt:
            messages.insert(0, Message(role="system", content=self._system_prompt))
        async for chunk in self._llm.achat_stream(messages):
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def _run_async(self, summary_prompt: str) -> str:
        """异步执行完整编排流程，返回最终汇总答案。"""
        results = await self._collect_sub_results()
        if all(not r.success for r in results):
            raise AllSubAgentsFailed([r.error or "unknown error" for r in results])
        return await self._summarize(results, summary_prompt)

    # ── 公共接口 ──────────────────────────────────────────────────────────────

    def run(self, summary_prompt: str) -> str:
        """同步执行多 Agent 任务编排，返回汇总后的最终答案字符串。"""
        return asyncio.run(self._run_async(summary_prompt))

    def run_stream(self, summary_prompt: str) -> Iterator[str]:
        """同步流式执行：子 Agent 阶段阻塞，汇总 LLM 阶段逐 token 真实 yield。

        实现方式：
          1. asyncio.run() 阻塞收集所有子 Agent 结果
          2. 后台线程运行异步流式汇总，通过 queue.Queue 将 token 传递给同步生成器
          3. 主线程逐 token yield，无需等待汇总完成后才开始 yield
        """
        _SENTINEL = object()

        async def _collect():
            results = await self._collect_sub_results()
            if all(not r.success for r in results):
                raise AllSubAgentsFailed([r.error or "unknown error" for r in results])
            return results

        results = asyncio.run(_collect())

        # 用后台线程 + 队列实现真正的流式 yield
        token_queue: queue.Queue = queue.Queue()

        def _stream_worker():
            async def _run():
                try:
                    async for token in self._summarize_stream(results, summary_prompt):
                        token_queue.put(token)
                except Exception as exc:
                    token_queue.put(exc)
                finally:
                    token_queue.put(_SENTINEL)

            loop = asyncio.new_event_loop()

            def _ignore_closed_loop(lp, context):
                exc = context.get("exception")
                if isinstance(exc, RuntimeError) and "Event loop is closed" in str(exc):
                    return
                lp.default_exception_handler(context)

            loop.set_exception_handler(_ignore_closed_loop)
            try:
                loop.run_until_complete(_run())
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                loop.close()

        thread = threading.Thread(target=_stream_worker, daemon=True)
        thread.start()

        while True:
            item = token_queue.get()
            if item is _SENTINEL:
                break
            if isinstance(item, BaseException):
                raise item
            yield item

        thread.join()
