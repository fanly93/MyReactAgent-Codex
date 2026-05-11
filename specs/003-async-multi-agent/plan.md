# Implementation Plan: 流式响应 + 多 Agent 编排（Phase 2）

**Branch**: `003-async-multi-agent` | **Date**: 2026-05-11 | **Spec**: [spec.md](spec.md)  
**Input**: Phase 2 — 在 Phase 1.5 同步 ReactAgent + litellm 基础上，新增流式响应与多 Agent 编排两大能力

---

## Summary

Phase 2 在已有的同步 ReAct Agent 基础上新增三项能力：

1. **LLMClient 异步实现**：将 Phase 1.5 中 `achat()` / `achat_stream()` 的 `NotImplementedError` 存根替换为真实实现，支持 openai SDK 和 litellm 两条路径。
2. **ReactAgent 异步接口**：新增 `arun()` 和 `arun_stream()` 方法（`run()` 和 `run_stream()` 不变）；`run_stream()` 已在 Phase 1.5 中实现，Phase 2 无需修改。
3. **OrchestratorAgent**：全新的多 Agent 编排层，支持并行（asyncio.gather）和串行（system_prompt 注入）两种模式，汇总阶段调用自身 LLM 生成最终答案。

附带补充：`on_tool_error` 独立回调事件（DI-003）、`AllSubAgentsFailed` 异常类、`OrchestratorDepthError` 异常类。

---

## Technical Context

**Language/Version**: Python 3.11+（asyncio、TaskGroup、asyncio.gather 均原生支持）  
**Primary Dependencies**: `openai>=1.0.0`（AsyncOpenAI）、`litellm>=1.0`（acompletion，可选）、`pydantic>=2.0.0`、`pytest-asyncio>=0.23`（新增 dev 依赖）  
**Storage**: 无（无持久化层变更）  
**Testing**: `pytest` + `pytest-asyncio` + `pytest-mock`；asyncio_mode = "auto"  
**Target Platform**: Python 3.11+ 兼容的任何环境  
**Project Type**: 框架库（library）  
**Performance Goals**: 并行模式总耗时 ≤ 最慢子 Agent × 1.5；`run_stream()` 首 token 时间 ≤ 非流式的 20%  
**Constraints**: 同步 `run()` / `run_stream()` 接口签名不变；零全局可变状态；工具接口 Phase 2 保持同步

---

## Constitution Check

- [x] **I. Readability** — 所有新增方法与对应同步版本结构平行，便于学习对比；`OrchestratorAgent` 代码路径简洁，无嵌套 callback hell。
- [x] **II. Dependencies** — 新增 `pytest-asyncio` 仅为 dev 依赖（测试工具，必要）；`asyncio` 为标准库；不引入其他新依赖。
- [x] **III. Explicit** — 并行/串行模式通过 `mode` 参数显式选择，无隐式推断；`AllSubAgentsFailed` 以类型化异常代替静默失败；`on_tool_error` 是明确的新事件，非复用 `on_error`。
- [x] **IV. Layer Boundaries** — `OrchestratorAgent` 在 `agent/` 层调用 `ReactAgent.arun()`，位于 agent 层（orchestrator 子层），符合 `agent → orchestrator` 顺序；`LLMClient` 在 `llm/` 层，不跨层。
- [x] **V. Phase Gate** — Phase 1 完成标志（`examples/01_basic_tool_use.py`）已通过；Phase 1.5 前置任务已完成（litellm 接入 + `run_stream()` 实现）；Phase 2 在此基础上扩展。
- [x] **VI. Observability** — `arun()` / `arun_stream()` 使用与 `run()` / `run_stream()` 完全相同的 `_emit()` 调用点，`on_tool_error` 通过 `_emit()` 触发，无散落 print。
- [x] **VII. Event Format** — 所有新事件遵循 `CallbackEvent` envelope，`on_tool_error` data 字段结构已在 data-model.md 中定义。
- [x] **VIII. Async Rules** — Phase 2 引入 `async`/`await`；工具执行通过 `run_in_executor` 包装避免阻塞 event loop；`OrchestratorAgent.run()` 通过 `asyncio.run()` 在同步上下文桥接，有文档说明使用场景限制。
  > **命名偏差说明（已接受）**：宪法 VIII 规定异步流式方法名为 `async def run_stream()`，本 Phase 采用 `arun_stream()` 命名，以遵循 `arun / arun_stream` 对称原则（与 `run / run_stream` 对称），保持 API 一致性。此命名满足宪法意图（流式异步输出），偏差已评估接受。
- [x] **IX. Retry/Fallback** — `achat()` / `achat_stream()` 继承 openai SDK `max_retries=3` 和 litellm `num_retries=3`；子 Agent 超时通过 `asyncio.wait_for(timeout=self.timeout)` 处理，失败记录为 `SubTaskResult(success=False)`。
- [x] **X. Tests** — 计划新增：`tests/unit/test_async_llm_client.py`、`tests/unit/test_async_agent.py`、`tests/unit/test_orchestrator.py`；Phase 1 100 个单元测试继续全部通过（SC-004）。
- [x] **XI. HITL** — Phase 2 不引入新的 destructive 工具；HITL 完整实现延至 Phase 4（DI-004）。
- [x] **XII. Session Isolation** — `OrchestratorAgent` 不持有子 Agent 之间的共享 memory；每个子 Agent 的 `_memory` 完全独立；`_set_system_prompt_temporarily()` 用 try/finally 确保不污染子 Agent 实例状态；无全局变量引入。
- [x] **XIII. Context Management** — 现有 `ConversationMemory` 不变；`OrchestratorAgent` 对汇总 LLM 使用独立的 `LLMClient`，不共享子 Agent 的 memory。
- [x] **XIV. Validation** — `SubTaskResult` 使用 Pydantic BaseModel；OrchestratorAgent 构造时验证 tasks 字典结构。
- [x] **XV. Security** — 汇总上下文构建时，子 Agent 输出以结构化格式注入消息，不直接插入系统提示字符串；工具权限体系不变。
- [x] **XVI. Ecosystem** — 不影响 MCP/Skill 扩展路径；OrchestratorAgent 可作为 Phase 4 server 层的后端 Agent。

---

## Project Structure

### Documentation（本 feature）

```
specs/003-async-multi-agent/
├── spec.md              # 需求规范
├── plan.md              # 本文件
├── research.md          # 技术选型研究
├── data-model.md        # 实体模型
├── quickstart.md        # 使用场景
├── contracts/
│   ├── llm-client.md    # LLMClient 接口契约
│   ├── react-agent.md   # ReactAgent 接口契约
│   └── orchestrator-agent.md  # OrchestratorAgent 接口契约
└── tasks.md             # 任务分解（/speckit-tasks 生成）
```

### Source Code（变更清单）

```
myreactagent/
├── llm/
│   └── client.py                  # 修改：实现 achat() / achat_stream()
├── agent/
│   ├── react.py                   # 修改：新增 arun() / arun_stream() / _set_system_prompt_temporarily()
│   └── orchestrator.py            # 新建：OrchestratorAgent
├── callbacks/
│   └── base.py                    # 修改：新增 on_tool_error() 方法
├── schemas/
│   ├── events.py                  # 不变（NextStep 枚举已有 HANDOFF）
│   ├── subtask.py                 # 新建：SubTaskResult
│   └── tools.py                   # 修改：ToolResult 新增 exception_raised 字段
└── exceptions.py                  # 修改：新增 AllSubAgentsFailed / OrchestratorDepthError

tests/
├── unit/
│   ├── test_async_llm_client.py   # 新建：achat / achat_stream 单元测试
│   ├── test_async_agent.py        # 新建：arun / arun_stream 单元测试
│   └── test_orchestrator.py       # 新建：OrchestratorAgent 单元测试
└── integration/
    └── test_phase2.py             # 新建：Phase 2 集成测试（RUN_INTEGRATION_TESTS 门控）

examples/
├── 03_streaming_agent.py          # 新建：Phase 2 完成标志
└── 04_multi_agent.py              # 新建：Phase 2 完成标志

pyproject.toml                     # 修改：dev 依赖新增 pytest-asyncio>=0.23
```

---

## 架构设计

### 1. LLMClient 异步扩展

```
LLMClient.__init__()
  ├── self._client = openai.OpenAI(...)      [同步，已有]
  └── self._async_client = None              [新增：懒加载标志]

LLMClient._async_openai_client  (@property，懒加载)
  └── if self._async_client is None:
        self._async_client = openai.AsyncOpenAI(
            api_key=resolved_api_key,
            base_url=resolved_base_url,
            max_retries=3,
        )
      return self._async_client

LLMClient.achat(messages, tools) [async]
  ├── openai 后端：await self._async_openai_client.chat.completions.create(...)
  └── litellm 后端：await litellm.acompletion(model, messages, ...)

LLMClient.achat_stream(messages, tools) [async generator]
  ├── openai 后端：stream = await self._async_openai_client.chat.completions.create(stream=True, ...)
  │              async for chunk in stream: yield chunk
  └── litellm 后端：stream = await litellm.acompletion(stream=True, ...)
                    async for chunk in stream:
                      if not chunk.choices: continue  [过滤 sentinel]
                      yield chunk
```

### 2. ReactAgent 异步扩展

`arun()` 的内部结构完全平行于 `run()`：

```
arun(user_message)
  ├── run_id = uuid4()
  ├── _memory.add(user message)
  ├── _emit(on_agent_start)
  ├── for iteration in range(max_iterations):
  │     _emit(on_llm_start)
  │     response = await _llm.achat(messages, tools)
  │     _emit(on_llm_end)
  │     next_step = _decide_next_step(finish_reason)
  │     if STOP: return final_answer
  │     if CONTINUE:
  │         _memory.add(assistant_msg with tool_calls)
  │         tool_messages = await _execute_tool_calls_async(raw_tcs, run_id)
  │         [各工具通过 run_in_executor 包装同步执行]
  │         _memory.add(tool_messages)
  └── 安全兜底：发最后一条消息后 await _llm.achat(messages, tools=None)
```

`arun_stream()` 的内部结构完全平行于 `run_stream()`：

```
arun_stream(user_message) [async generator]
  ├── for iteration in range(max_iterations):
  │     async for chunk in _llm.achat_stream(messages, tools):
  │       累积 accumulated_content 和 accumulated_tool_calls
  │     if tool_calls: 执行工具，continue
  │     if stop: yield from accumulated_content; return
  └── 安全兜底：async for chunk in _llm.achat_stream(messages, tools=None): yield token
```

**工具异步包装方案**（保持工具接口同步，避免事件循环阻塞）：

```python
async def _execute_tool_calls_async(self, tool_calls, run_id):
    loop = asyncio.get_running_loop()
    tool_messages = []
    for tc in tool_calls:
        # on_tool_start emit (async-safe)
        self._emit("on_tool_start", {...}, run_id)
        # 同步工具通过 run_in_executor 包装
        result = await loop.run_in_executor(
            None,
            functools.partial(self._tools.execute, tool_name, args, tool_call_id=tc.id)
        )
        # on_tool_end + on_tool_error emit
        self._emit("on_tool_end", {...}, run_id)
        if result.exception_raised:
            self._emit("on_tool_error", {...}, run_id)
        tool_messages.append(result.to_message())
    return tool_messages
```

### 3. OrchestratorAgent 架构

```
OrchestratorAgent
  ├── _llm: LLMClient           (汇总 LLM，独立于子 Agent)
  ├── tasks: list[TaskSpec]     ({"agent": ReactAgent, "task": str})
  ├── mode: "parallel" | "serial"
  ├── timeout: float
  └── _depth: int               (嵌套深度追踪)

run(summary_prompt) → asyncio.run(_run_async(summary_prompt))

run_stream(summary_prompt):
  results = asyncio.run(_collect_sub_results())  [同步阻塞等待所有子 Agent]
  if all failed: raise AllSubAgentsFailed
  for token in _summarize_stream(results, summary_prompt):
    yield token

_run_async(summary_prompt):
  results = await _run_parallel_async()  or  _run_serial_async()
  if all(not r.success for r in results): raise AllSubAgentsFailed
  return await _summarize(results, summary_prompt)

_run_parallel_async():
  raw = await asyncio.gather(
    *[_run_sub_agent(t["agent"], t["task"], agent_id) for i, t in enumerate(tasks)],
    return_exceptions=True  # 捕获 BaseException（如 CancelledError）防止整体崩溃
  )
  # 将逸出的 BaseException 也转为 SubTaskResult(success=False)
  return [r if isinstance(r, SubTaskResult) else SubTaskResult(success=False, error=...) for r in raw]

_run_serial_async():
  prior = None
  for agent, task in tasks:
    result = await _run_sub_agent(agent, task, prior)
    prior = result.output if result.success else f"[失败: {result.error}]"
  return results

_run_sub_agent(agent, task, prior_output):
  if prior_output is not None:
    with agent._set_system_prompt_temporarily(augmented_prompt):
      try:
        output = await asyncio.wait_for(agent.arun(task), timeout)
        return SubTaskResult(success=True, output=output, ...)
      except (Exception, asyncio.TimeoutError) as e:
        return SubTaskResult(success=False, error=str(e), ...)
  else:
    ... (same without context injection)

_summarize(results, summary_prompt):
  context = build_summary_context(results)
  messages = [Message(role="user", content=f"{context}\n\n{summary_prompt}")]
  if self.system_prompt:
    messages.insert(0, Message(role="system", content=self.system_prompt))
  response = await self._llm.achat(messages)
  return response.choices[0].message.content

_summarize_stream(results, summary_prompt):  [async generator，由 run_stream 后台线程调用]
  context = build_summary_context(results)
  messages = [...]
  async for chunk in self._llm.achat_stream(messages):
    if chunk.choices and chunk.choices[0].delta.content:
      yield chunk.choices[0].delta.content
```

### 4. on_tool_error 事件触发时机

```
ReactAgent._execute_tool_calls() / _execute_tool_calls_async():
  result = ToolRegistry.execute(...)   [内部捕获异常，exception_raised=True 时标记]
  _emit("on_tool_end", {success=False, ...})
  if result.exception_raised:          [新增判断]
    _emit("on_tool_error", {
      "tool_name": ...,
      "tool_call_id": ...,
      "error_type": result.error_type,
      "error_message": result.error_message,
    })
```

### 5. 串行模式 system_prompt 注入细节

直接操作 `_memory._messages` 列表，无需在 `ConversationMemory` 上新增任何公开方法：

```python
_MAX_PRIOR_CHARS = 2000  # spec Edge Cases 约束

@contextmanager
def _set_system_prompt_temporarily(self, new_prompt: str | None):
    original_prompt = self.system_prompt
    msg_list = self._memory._messages
    original_sys_idx = next(
        (i for i, m in enumerate(msg_list) if m.role == "system"), None
    )
    original_sys_msg = msg_list[original_sys_idx] if original_sys_idx is not None else None

    try:
        self.system_prompt = new_prompt
        if original_sys_idx is not None and new_prompt:
            msg_list[original_sys_idx] = Message(role="system", content=new_prompt)
        elif original_sys_idx is not None and not new_prompt:
            msg_list.pop(original_sys_idx)
        elif new_prompt:
            msg_list.insert(0, Message(role="system", content=new_prompt))
        yield
    finally:
        self.system_prompt = original_prompt
        # 恢复原始系统消息
        current_sys_idx = next(
            (i for i, m in enumerate(msg_list) if m.role == "system"), None
        )
        if original_sys_msg and current_sys_idx is not None:
            msg_list[current_sys_idx] = original_sys_msg
        elif original_sys_msg and current_sys_idx is None:
            msg_list.insert(0, original_sys_msg)
        elif not original_sys_msg and current_sys_idx is not None:
            msg_list.pop(current_sys_idx)
```

**注意**: 直接访问 `_memory._messages` 是 ReactAgent 内部操作，仅限 `_set_system_prompt_temporarily()` 使用，不对外暴露。`ConversationMemory` 保持不变。

---

## 实现顺序

### 阶段 A：基础层（无外部依赖）

**A1. pyproject.toml** — 添加 `pytest-asyncio>=0.23` 到 dev 依赖；添加 `asyncio_mode = "auto"` 到 pytest 配置

**A2. exceptions.py** — 新增 `AllSubAgentsFailed` 和 `OrchestratorDepthError`

**A3. schemas/tools.py** — `ToolResult` 新增 `exception_raised: bool = False` 字段

**A4. schemas/subtask.py** — 新建 `SubTaskResult` Pydantic 模型

**A5. callbacks/base.py** — 新增 `on_tool_error(self, event) -> None` 空实现

### 阶段 B：LLMClient 异步实现

**B1. llm/client.py** — 实现 `_async_openai_client` 懒加载 property + `achat()` + `achat_stream()`（openai 和 litellm 两条路径）

**B2. tests/unit/test_async_llm_client.py** — mock 测试（mock openai.AsyncOpenAI + litellm.acompletion）

### 阶段 C：ReactAgent 异步扩展

**C1. agent/react.py** — 实现 `_execute_tool_calls_async()`（run_in_executor 包装）+ `on_tool_error` 触发（需先完成 A5 + A3）

**C2. agent/react.py** — 实现 `arun()` + `arun_stream()`（依赖 B1 的 achat/achat_stream）

**C3. agent/react.py** — 实现 `_set_system_prompt_temporarily()` contextmanager

**C4. agent/react.py** — 实现 `_set_system_prompt_temporarily()` contextmanager：直接操作 `_memory._messages`，`ConversationMemory` 无需修改

**C5. tests/unit/test_async_agent.py** — 测试 arun / arun_stream / on_tool_error

### 阶段 D：OrchestratorAgent

**D1. agent/orchestrator.py** — 新建完整实现（依赖 C2 的 arun）

**D2. tests/unit/test_orchestrator.py** — mock 子 Agent 测试（并行/串行/失败/超时）

### 阶段 E：示例 + 集成测试

**E1. examples/03_streaming_agent.py** — 演示 run_stream + arun_stream

**E2. examples/04_multi_agent.py** — 演示 OrchestratorAgent 并行 + 串行

**E3. tests/integration/test_phase2.py** — 集成测试（RUN_INTEGRATION_TESTS=1 门控）

---

## 关键实现细节

### _set_system_prompt_temporarily() 实现方案（直接操作内部列表）

`ConversationMemory` 不新增任何公开方法，直接在 `_set_system_prompt_temporarily()` 中操作 `_memory._messages` 列表：

```python
@contextmanager
def _set_system_prompt_temporarily(self, new_prompt: str | None):
    original_prompt = self.system_prompt
    # 保存原始 memory 内容（深拷贝是多余的，只需记录索引）
    msg_list = self._memory._messages
    original_sys_idx = next(
        (i for i, m in enumerate(msg_list) if m.role == "system"), None
    )
    original_sys_msg = msg_list[original_sys_idx] if original_sys_idx is not None else None
    
    try:
        self.system_prompt = new_prompt
        if original_sys_idx is not None and new_prompt:
            msg_list[original_sys_idx] = Message(role="system", content=new_prompt)
        elif original_sys_idx is not None and not new_prompt:
            msg_list.pop(original_sys_idx)
        elif new_prompt:
            msg_list.insert(0, Message(role="system", content=new_prompt))
        yield
    finally:
        self.system_prompt = original_prompt
        # 恢复系统消息
        current_sys_idx = next(
            (i for i, m in enumerate(msg_list) if m.role == "system"), None
        )
        if original_sys_msg and current_sys_idx is not None:
            msg_list[current_sys_idx] = original_sys_msg
        elif original_sys_msg and current_sys_idx is None:
            msg_list.insert(0, original_sys_msg)
        elif not original_sys_msg and current_sys_idx is not None:
            msg_list.pop(current_sys_idx)
```

**注意**: 直接访问 `_memory._messages` 是内部操作，仅限 ReactAgent 内部方法使用，不暴露给外部。

### prior_output 截断逻辑

```python
_MAX_PRIOR_CHARS = 2000  # spec Edge Cases

def _build_prior_injection(prior_output: str | None) -> str | None:
    if prior_output is None:
        return None
    truncated = prior_output[:_MAX_PRIOR_CHARS]
    if len(prior_output) > _MAX_PRIOR_CHARS:
        truncated += "...[已截断]"
    return f"\n\n## 前置任务结果\n{truncated}"
```

### 汇总上下文构建

```python
def _build_summary_context(results: list[SubTaskResult]) -> str:
    lines = []
    for i, r in enumerate(results, 1):
        if r.success:
            lines.append(f"子任务 {i}（{r.task}）\n结果：{r.output}")
        else:
            lines.append(f"子任务 {i}（{r.task}）\n执行失败：{r.error}")
    return "\n\n".join(lines)
```

---

## 测试覆盖设计

### test_async_llm_client.py

| 测试用例 | 描述 |
|---------|------|
| `test_achat_openai_backend` | mock AsyncOpenAI，验证 achat() 返回正确响应 |
| `test_achat_litellm_backend` | mock litellm.acompletion，验证 achat() 调用参数 |
| `test_achat_stream_openai` | mock AsyncOpenAI stream，验证 async for 可消费 |
| `test_achat_stream_litellm` | mock litellm stream，验证空 choices 过滤 |
| `test_achat_litellm_not_installed` | 未安装 litellm 时仍抛 LiteLLMNotInstalledError |

### test_async_agent.py

| 测试用例 | 描述 |
|---------|------|
| `test_arun_returns_string` | 基本 arun()，mock achat，返回字符串 |
| `test_arun_with_tool_calls` | arun() 中工具调用流程（CONTINUE → STOP） |
| `test_arun_stream_yields_tokens` | arun_stream() yield 正确 token 序列 |
| `test_arun_stream_with_tool_calls` | arun_stream() 工具调用期间不 yield |
| `test_on_tool_error_emitted` | exception_raised=True 时 on_tool_error 被触发 |
| `test_arun_callbacks_consistent` | arun() 与 run() 触发相同事件类型和顺序 |
| `test_arun_safety_net` | max_iterations 安全兜底在 arun() 中同样触发 |
| `test_set_system_prompt_temporarily` | 正常路径：修改后恢复 |
| `test_set_system_prompt_temporarily_on_exception` | 异常路径：finally 确保恢复 |

### test_orchestrator.py

| 测试用例 | 描述 |
|---------|------|
| `test_parallel_mode_gathers_results` | mock 2 个子 Agent，验证并行执行并汇总 |
| `test_parallel_mode_one_failure` | 一个失败一个成功，汇总答案包含失败说明 |
| `test_parallel_mode_all_failure` | 全部失败抛出 AllSubAgentsFailed |
| `test_serial_mode_context_injection` | 串行模式下前置结果注入 system_prompt |
| `test_serial_mode_prompt_restored` | 子 Agent 执行后 system_prompt 恢复原值 |
| `test_serial_mode_prior_truncation` | prior_output > 2000 字符时截断 |
| `test_timeout_handling` | 子 Agent 超时返回 SubTaskResult(success=False) |
| `test_run_stream_yields_summary_tokens` | run_stream() 汇总阶段 yield token |
| `test_depth_limit` | _depth >= max_depth 时构造抛出 OrchestratorDepthError |
| `test_sub_agent_isolation` | 各子 Agent history 互不影响 |

---

## __init__.py 导出规划

```python
# myreactagent/__init__.py 现有导出（不变）
from myreactagent.agent.react import ReactAgent
from myreactagent.callbacks.base import BaseCallbackHandler
from myreactagent.callbacks.console import ConsoleCallbackHandler

# Phase 2 新增导出
from myreactagent.agent.orchestrator import OrchestratorAgent
from myreactagent.exceptions import AllSubAgentsFailed, OrchestratorDepthError
from myreactagent.schemas.subtask import SubTaskResult
```

---

## 复杂度追踪（宪法违规记录）

> 本 Phase 无违规项。

| 违规 | 为何需要 | 拒绝的更简单方案 |
|------|---------|----------------|
| 无 | — | — |

---

## Phase 2 完成标志

1. `examples/03_streaming_agent.py` 在终端实时逐字显示 Agent 回答（手动验收）
2. `examples/04_multi_agent.py` 展示 OrchestratorAgent 调度 2 个子 Agent 协作，输出综合答案（手动验收）
3. `pytest tests/ -v` 全部通过（Phase 1 的 100 个测试 + Phase 2 新增测试）
4. `run_stream()` 首 token 时间 ≤ 非流式的 20%（集成测试计时，SC-001）
5. OrchestratorAgent 并行总耗时 ≤ 最慢子 Agent × 1.5（SC-003）
