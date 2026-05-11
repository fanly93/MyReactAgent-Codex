# Phase 2 数据模型

**功能**: 流式响应 + 多 Agent 编排  
**版本**: Phase 2 | **日期**: 2026-05-11

---

## 一、现有实体扩展

### 1.1 LLMClient（扩展）

**文件**: `myreactagent/llm/client.py`

| 字段/方法 | 类型 | 变化 | 说明 |
|-----------|------|------|------|
| `_client` | `openai.OpenAI` | 不变 | 同步 OpenAI 客户端 |
| `_async_openai_client` | `property → openai.AsyncOpenAI` | **新增** | 懒加载异步 OpenAI 客户端 |
| `chat()` | `sync method` | 不变 | 同步非流式调用 |
| `chat_stream()` | `sync method` | 不变 | 同步流式调用 |
| `achat()` | `async method → Any` | **实现**（替换 NotImplementedError） | 异步非流式调用，openai/litellm 双后端 |
| `achat_stream()` | `async generator → AsyncIterator[Any]` | **实现**（替换 NotImplementedError） | 异步流式调用，openai/litellm 双后端 |

**约束**:
- `achat()` / `achat_stream()` 签名与 `chat()` / `chat_stream()` 完全一致（参数：`messages, tools=None`）
- openai 后端：`await self._async_openai_client.chat.completions.create(...)`
- litellm 后端：`await litellm.acompletion(...)` / `litellm.acompletion(stream=True)` 返回 async iterator
- litellm 流式同样需要过滤 `choices=[]` 的 sentinel chunk

---

### 1.2 ReactAgent（扩展）

**文件**: `myreactagent/agent/react.py`

| 方法 | 返回类型 | 变化 | 说明 |
|------|---------|------|------|
| `run()` | `str` | 不变 | 同步非流式（Phase 1 接口） |
| `run_stream()` | `Iterator[str]` | 不变 | 同步流式（Phase 1.5 接口） |
| `arun()` | `Coroutine[str]` | **新增** | 异步非流式，`async def`，`await achat()` |
| `arun_stream()` | `AsyncIterator[str]` | **新增** | 异步流式，async generator，`await achat_stream()` |
| `_set_system_prompt_temporarily()` | `contextmanager` | **新增** | 临时修改 system_prompt + memory 系统消息，用于串行 Orchestrator |

**arun() 内部结构**:
- 与 `run()` 逻辑完全平行
- 工具调用通过 `asyncio.get_event_loop().run_in_executor(None, ...)` 包装（保持工具接口同步）
- 回调事件触发时机与 `run()` 完全一致（FR-010）
- 安全兜底同样适用（宪法 XVII）

**arun_stream() 内部结构**:
- 与 `run_stream()` 逻辑完全平行
- 调用 `async for chunk in self._llm.achat_stream(...)` 消费异步流
- 工具调用期间不 yield（spec Q1 澄清）
- 安全兜底同样适用

**_set_system_prompt_temporarily() 设计**:
```
contextmanager 语义：
  进入时：
    1. 保存 self.system_prompt（原始值）
    2. 保存 self._memory 中 role=system 消息（原始值）
    3. 设置新 system_prompt
    4. 替换 memory 中的系统消息（或清空 memory 的系统消息并重新添加）
  退出时（try/finally）：
    1. 恢复 self.system_prompt
    2. 恢复 memory 中的系统消息
```

---

### 1.3 BaseCallbackHandler（扩展）

**文件**: `myreactagent/callbacks/base.py`

| 方法 | 变化 | 说明 |
|------|------|------|
| `on_agent_start` | 不变 | |
| `on_llm_start` | 不变 | |
| `on_llm_end` | 不变 | |
| `on_tool_start` | 不变 | |
| `on_tool_end` | 不变 | |
| `on_agent_end` | 不变 | |
| `on_error` | 不变 | |
| `on_tool_error` | **新增** | 工具执行抛出未处理异常时触发（DI-003） |

`on_tool_error` event `data` 字段：
```json
{
  "tool_name": "string",
  "tool_call_id": "string",
  "error_type": "string",       // 异常类名
  "error_message": "string"     // 异常消息
}
```

---

### 1.4 ToolResult（扩展）

**文件**: `myreactagent/schemas/tools.py`

| 字段 | 类型 | 变化 | 说明 |
|------|------|------|------|
| `tool_call_id` | `str` | 不变 | |
| `success` | `bool` | 不变 | |
| `content` | `Any` | 不变 | |
| `error` | `str \| None` | 不变 | |
| `error_type` | `str \| None` | 不变（已有） | |
| `error_message` | `str \| None` | 不变（已有） | |
| `exception_raised` | `bool` | **新增** | `True` 表示工具执行过程中捕获到未处理异常，触发 `on_tool_error` |

**约束**: `exception_raised=True` 时，ReactAgent 的 `_execute_tool_calls()` 在触发 `on_tool_end(success=False)` 后额外触发 `on_tool_error`。

---

## 二、新增实体

### 2.1 SubTaskResult

**文件**: `myreactagent/schemas/subtask.py`（新建）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `agent_id` | `str` | 非空 | 子 Agent 标识符（默认使用 `agent.session_id`） |
| `task` | `str` | 非空 | 分配给该 Agent 的任务描述 |
| `output` | `str \| None` | nullable | 执行成功时的输出字符串 |
| `success` | `bool` | 必填 | 执行是否成功 |
| `error` | `str \| None` | nullable | 执行失败时的错误信息 |

**状态约束**:
- `success=True` 时 `output` 不为 None，`error` 为 None
- `success=False` 时 `output` 为 None，`error` 不为 None

---

### 2.2 OrchestratorAgent（新增）

**文件**: `myreactagent/agent/orchestrator.py`（新建）

**构造参数**:

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `tasks` | `list[dict]` | 必填 | `[{"agent": ReactAgent, "task": str}]` 配对列表 |
| `model` | `str \| None` | `None` | 汇总 LLM 的模型名，None 时从环境变量读取 |
| `base_url` | `str \| None` | `None` | 汇总 LLM 的 base_url |
| `api_key` | `str \| None` | `None` | 汇总 LLM 的 api_key |
| `system_prompt` | `str \| None` | `None` | 汇总 LLM 的系统提示 |
| `mode` | `Literal["parallel", "serial"]` | `"parallel"` | 执行模式 |
| `timeout` | `float` | `60.0` | 子 Agent 超时秒数（默认 60s，spec Assumptions） |
| `callbacks` | `list[BaseCallbackHandler] \| None` | `None` | Orchestrator 自身的回调处理器 |
| `_depth` | `int` | `0` | 嵌套深度（内部参数，用于深度限制检查） |
| `max_depth` | `int` | `3` | 最大嵌套深度（spec Edge Cases） |

**公共方法**:

| 方法 | 返回类型 | 说明 |
|------|---------|------|
| `run(summary_prompt: str) → str` | `str` | 同步非流式，`asyncio.run(self._run_async(summary_prompt))` 包装 |
| `run_stream(summary_prompt: str) → Iterator[str]` | `Iterator[str]` | 同步流式，子 Agent 阶段阻塞，汇总阶段 yield token |

**私有方法**:

| 方法 | 说明 |
|------|------|
| `_run_async(summary_prompt: str) → str` | 核心 async 执行路径 |
| `_run_parallel_async() → list[SubTaskResult]` | 并行模式：asyncio.gather |
| `_run_serial_async() → list[SubTaskResult]` | 串行模式：顺序执行，系统提示注入 |
| `_run_sub_agent(agent, task, prior_output) → SubTaskResult` | 执行单个子 Agent |
| `_summarize(results, summary_prompt) → str` | 调用汇总 LLM 生成最终答案 |
| `_summarize_stream(results, summary_prompt) → Iterator[str]` | 流式汇总 |

**执行流程（并行模式）**:
```
run(summary_prompt)
  → asyncio.run(_run_async)
    → _run_parallel_async()
      → asyncio.gather(*[_run_sub_agent(a, t, None) for a, t in tasks], return_exceptions=True)
      → 整理结果为 list[SubTaskResult]
      → 若全部失败：raise AllSubAgentsFailed(errors)
    → _summarize(results, summary_prompt)
      → 构建汇总上下文（成功 results + 失败说明）
      → 调用汇总 LLM（OrchestratorAgent 自身的 LLMClient）
      → 返回最终答案
```

**执行流程（串行模式）**:
```
_run_serial_async()
  → prior_output = None
  → for agent, task in tasks:
      prior_output = await _run_sub_agent(agent, task, prior_output)
      若失败：prior_output 保留 error 信息供后续任务参考
```

**子 Agent 超时处理**:
```python
try:
    result = await asyncio.wait_for(agent.arun(task), timeout=self.timeout)
except asyncio.TimeoutError:
    return SubTaskResult(success=False, error=f"Sub-agent timed out after {self.timeout}s")
```

---

### 2.3 AllSubAgentsFailed（新增异常）

**文件**: `myreactagent/exceptions.py`（追加）

```python
class AllSubAgentsFailed(RuntimeError):
    """所有子 Agent 全部失败时由 OrchestratorAgent 抛出。"""
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(f"All {len(errors)} sub-agents failed. Errors: {errors}")
```

---

### 2.4 OrchestratorDepthError（新增异常）

**文件**: `myreactagent/exceptions.py`（追加）

```python
class OrchestratorDepthError(RuntimeError):
    """OrchestratorAgent 嵌套深度超过 max_depth 时抛出。"""
    def __init__(self, depth: int, max_depth: int) -> None:
        super().__init__(
            f"OrchestratorAgent nesting depth {depth} exceeds max_depth={max_depth}"
        )
```

---

## 三、实体关系图

```
LLMClient
  ├── _client: openai.OpenAI            (同步，已有)
  ├── _async_openai_client: AsyncOpenAI (异步，新增懒加载 property)
  ├── chat() / chat_stream()             (同步，不变)
  └── achat() / achat_stream()           (异步，新增)

ReactAgent
  ├── _llm: LLMClient                   (使用上述新增异步方法)
  ├── run() / run_stream()               (同步，不变)
  └── arun() / arun_stream()             (异步，新增)

OrchestratorAgent
  ├── _llm: LLMClient                   (汇总 LLM)
  ├── tasks: [{agent: ReactAgent, task: str}]
  ├── run() / run_stream()               (同步包装)
  └── _run_async() → SubTaskResult[]    (核心异步路径)
        └── 触发 ReactAgent.arun()

SubTaskResult                           (OrchestratorAgent 内部 DTO)

AllSubAgentsFailed ─────────────────── (全部失败时 OrchestratorAgent 抛出)
OrchestratorDepthError ─────────────── (深度超限时抛出)

BaseCallbackHandler
  └── on_tool_error()                   (新增，DI-003)

ToolResult
  └── exception_raised: bool            (新增，用于触发 on_tool_error)
```

---

## 四、状态转换：OrchestratorAgent 执行

```
[INIT]
  │
  ▼
[VALIDATE] ─── depth > max_depth ──▶ OrchestratorDepthError
  │
  ▼ tasks 非空
[DISPATCH] ─── parallel ──▶ asyncio.gather() ──▶ [COLLECT_RESULTS]
           ─── serial ───▶ for loop ──────────▶ [COLLECT_RESULTS]
  │
[COLLECT_RESULTS]
  ├── 全部失败 ──▶ AllSubAgentsFailed
  └── 至少一个成功 ──▶ [SUMMARIZE]
       │
       ▼
  [SUMMARIZE] ──▶ 调用汇总 LLM ──▶ [DONE]
```
