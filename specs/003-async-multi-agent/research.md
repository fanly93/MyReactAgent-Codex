# Phase 2 技术研究报告：流式响应 + 多 Agent 编排

**生成时间**: 2026-05-11  
**依据**: 五框架分析报告（`reference_projects/multi_agent_orchestration_analysis.md`）+ 现有代码库审查

---

## 一、异步 LLM 客户端实现

### 决策：OpenAI 后端使用 AsyncOpenAI 懒加载

**选型**: `openai.AsyncOpenAI` 在属性访问时懒加载，与同步 `openai.OpenAI` 客户端并存于同一 `LLMClient` 实例中。

**理由**:
- `openai.AsyncOpenAI.__init__()` 是同步的（仅创建 httpx.AsyncClient 配置，不建立连接），可以在 `__init__` 中创建
- 但大多数用户只使用同步接口，在 `__init__` 中强制创建 async client 会增加不必要的初始化开销
- 懒加载模式（`@property` 或 `_async_client: AsyncOpenAI | None = None`）是更好的折中：首次调用 `achat()` 时初始化，此后复用

**替代方案（已否决）**:
- 每次 `achat()` 调用都创建新 `AsyncOpenAI` 实例：性能差（重复分配 httpx pool）
- 在 `__init__` 无条件创建：对同步用户无必要开销

**关键实现约束**: `AsyncOpenAI` 接受与 `OpenAI` 完全相同的构造参数（`api_key`, `base_url`, `max_retries`），签名可直接复用。

---

### 决策：litellm 后端使用 acompletion()

**选型**: `litellm.acompletion()` — litellm 内置的 async 方法，与 `litellm.completion()` 接口完全对称。

**理由**:
- litellm >= 1.0 已内置 `acompletion()`，无需额外依赖
- 返回值格式与 `completion()` 完全一致（同一 response schema），agent 代码零修改
- 流式：`acompletion(stream=True)` 返回 `AsyncIterator[ModelResponseChunk]`，与同步版本行为一致

**流式 chunk 过滤**: litellm 流式响应中可能出现 `choices=[]` 的 sentinel chunk（用于标记结束），需在异步流中同样过滤（与同步 `_stream_via_litellm()` 保持一致）。

---

## 二、ReactAgent 异步方法设计

### 决策：arun() 直接调用 achat()，不复用 run()

**选型**: `arun()` 是独立的 `async def` 方法，内部逻辑与 `run()` 平行，调用 `await self._llm.achat()` 和 `await self._execute_tool_calls_async()`。

**理由**:
- 宪法 VIII 明确要求："Mixing sync and async in the same call stack (blocking the event loop) is a **blocking defect** from Phase 2 onward"
- 不能用 `asyncio.run(self.arun())` 实现 `run()`，也不能在 `arun()` 中调用同步 `self._llm.chat()`（会阻塞 event loop）
- Phase 2 保留同步 `run()` 不变（向后兼容），`arun()` 新增

**工具执行异步化**: `_execute_tool_calls()` 目前是同步的（调用 `ToolRegistry.execute()`，工具本身是同步函数）。工具底层是同步 IO，在 `arun()` 中通过 `asyncio.get_event_loop().run_in_executor(None, sync_fn)` 包装，避免阻塞。Phase 2 工具仍为同步实现，Phase 3+ 再引入 async tool interface。

**已否决替代方案**:
- 用 `loop.run_until_complete()` 在同步代码中调用异步：相当于阻塞，违反宪法 VIII
- 完全重写为 async 并废弃 sync：破坏向后兼容，违反宪法 V

---

### 决策：arun_stream() 为 async generator

**选型**: `arun_stream()` 使用 `async def ... -> AsyncIterator[str]` + `yield` 实现，依赖 `await self._llm.achat_stream()` 返回的 `AsyncIterator[chunk]`。

**理由**:
- 与同步 `run_stream()` 在逻辑上完全对称，便于理解和测试
- `async for token in agent.arun_stream(...)` 是调用方最自然的使用方式
- 工具执行期间不 yield（spec Q1 澄清），行为与同步版本一致

**achat_stream() 返回类型**: `achat_stream()` 本身是 `async def` 方法返回 `AsyncIterator[Any]`（使用 `async for chunk in ...` + `yield chunk` 的 async generator 模式）。

---

## 三、OrchestratorAgent 架构设计

### 决策：使用 asyncio.gather() 实现并行

**选型**: `asyncio.gather(*[sub_agent.arun(task) for sub_agent, task in ...], return_exceptions=True)`

**理由（来自五框架分析）**:
- OpenAI Agents SDK: 使用 `asyncio.gather()` 批量执行工具（等价于 sub-agent as tool）
- hermes-agent: 使用 `asyncio.gather()` 的 MoA 模式
- LangGraph: Pregel 引擎内部 `asyncio.gather` 在同一 super-step 并发节点
- `return_exceptions=True` 是关键参数：允许部分 sub-agent 失败，OrchestratorAgent 收集所有结果后统一处理，不因单个失败而中止整体（FR-008）

**同步包装**: `OrchestratorAgent.run()` 内部调用 `asyncio.run(self._run_async())` 包装。若调用方已在 event loop 中（如 FastAPI），需检测并使用 `loop.create_task()` 或提示用户直接调用 async 方法。Phase 2 假设调用方在同步上下文（spec Assumptions）。

---

### 决策：串行模式使用 system_prompt 临时注入

**选型（来自 spec Q3 澄清 Option B）**: 临时追加到后置子 Agent 的 `system_prompt`，格式为 `"\n\n## 前置任务结果\n{prior_output}"`，单次运行后恢复原始值。

**理由**:
- hermes-agent 采用相同模式（`delegate_tool.py`）：上下文通过 system_prompt 注入，子 Agent 不感知父 Agent 历史
- 避免破坏 sub-agent 实例的对话历史（宪法 XII 隔离要求）
- `prior_output` 超过 2000 字符时截断并附加 `"...[已截断]"` 提示（spec Edge Cases）
- 恢复原始 system_prompt 时使用 `try/finally` 保证即使子 Agent 失败也能恢复

**已否决方案**:
- 将前置结果作为额外 user 消息注入：污染 sub-agent 的对话历史，复用时产生状态污染
- 共享全局 state dict（LangGraph 风格）：违反宪法 XII 零全局可变状态

**实现细节**: OrchestratorAgent 持有子 Agent 引用，串行执行时：
1. `original_prompt = sub_agent.system_prompt`（保存原始值）
2. `sub_agent.system_prompt = f"{original_prompt or ''}\n\n## 前置任务结果\n{truncated_prior}"`
3. `sub_agent._memory` 需要更新系统消息（因为系统消息已在 `__init__` 添加到 memory）
4. 执行后恢复（`try/finally`）

⚠️ **实现注意**: ReactAgent 的 `system_prompt` 字段更改后，`_memory` 中已有的系统消息不会自动更新。需要一个辅助方法 `_set_system_prompt_temporarily(new_prompt)` 来同步更新 memory 中的系统消息，并在 finally 中恢复。

---

### 决策：AllSubAgentsFailed 异常类设计

**选型**: 继承 `RuntimeError`，`errors: list[str]` 属性包含每个 sub-agent 的失败原因。

```python
class AllSubAgentsFailed(RuntimeError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(f"All {len(errors)} sub-agents failed: {errors}")
```

**触发条件**: 并行模式下 `asyncio.gather(return_exceptions=True)` 返回全部为 Exception 时；串行模式下所有任务都抛出异常时。

**不触发汇总 LLM**: 无有效结果可汇总，直接抛出（FR-008）。

---

## 四、on_tool_error 回调事件

### 决策：添加为独立方法，与 on_tool_end 共存

**选型**: 在 `BaseCallbackHandler` 添加 `on_tool_error(event)` 方法；在工具执行抛出未处理异常时同时触发 `on_tool_end(success=False)` 和 `on_tool_error`。

**实现机制**: 在 `ToolResult` schema 添加 `exception_raised: bool = False` 字段，`ToolRegistry.execute()` 捕获未处理异常时将该字段设为 `True`。ReactAgent 的 `_execute_tool_calls()` 检查该字段，追加 `on_tool_error` 事件触发。

**向后兼容**: 现有的 `on_tool_end(success=False)` 继续正常触发，`on_tool_error` 是额外触发。未覆盖 `on_tool_error` 的现有回调处理器无需修改（基类提供空实现）。

---

## 五、嵌套 OrchestratorAgent 深度限制

### 决策：通过 _depth 参数传递，超过 3 层抛出 OrchestratorDepthError

**选型**: `OrchestratorAgent` 构造时接受 `_depth: int = 0` 内部参数；子 Agent 如果是 `OrchestratorAgent` 则在执行前检查深度，超过 `max_depth=3` 时抛出 `OrchestratorDepthError`。

**已否决**:
- 全局计数器：违反宪法 XII 零全局可变状态
- 运行时检测（在 `_run_async` 中检查 tasks 是否包含 OrchestratorAgent）：更合理但需要在执行路径中传递深度信息，增加复杂度

Phase 2 暂不实现嵌套 Orchestrator（spec Edge Case 仅说明"超出时抛出明确错误"），实现为构造时检查 depth 参数。

---

## 六、测试基础设施

### 决策：添加 pytest-asyncio 依赖

**选型**: `pytest-asyncio >= 0.23` + `asyncio_mode = "auto"` 配置（在 `pyproject.toml` 的 `[tool.pytest.ini_options]` 中）。

**理由**: 测试 `async def` 方法（arun, arun_stream, achat）需要 async test runner。`asyncio_mode = "auto"` 使所有 `async def test_*` 自动被当作异步测试运行，无需手动添加 `@pytest.mark.asyncio` 装饰器。

**已否决**:
- `anyio` + `trio`：项目未使用 trio，asyncio 已足够
- 手动 `asyncio.run()` 包装测试：不支持 mock `await`，调试困难

---

## 七、关键实现风险

| 风险 | 严重性 | 缓解措施 |
|------|-------|---------|
| 同步工具在 async 上下文中阻塞 event loop | 高 | 使用 `run_in_executor(None, sync_fn)` 包装所有工具调用 |
| OrchestratorAgent.run() 在 event loop 内被调用 | 中 | Phase 2 注释说明仅适用同步上下文；Phase 4 提供 arun() |
| litellm 流式 async chunk 格式差异 | 中 | 与同步版本同样的 `if not chunk.choices: continue` 过滤 |
| 串行模式 memory 系统消息与 system_prompt 不同步 | 高 | 辅助方法 `_set_system_prompt_temporarily()` 同步更新 memory 中系统消息 |
| asyncio.gather(return_exceptions=True) 返回 BaseException | 低 | 结果处理时 `isinstance(r, BaseException)` 判断 |
