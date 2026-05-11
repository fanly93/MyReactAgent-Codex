# Tasks: 流式响应 + 多 Agent 编排（Phase 2）

**Input**: Design documents from `specs/003-async-multi-agent/`  
**Prerequisites**: plan.md ✓ · spec.md ✓ · research.md ✓ · data-model.md ✓ · contracts/ ✓ · quickstart.md ✓

> **注意**: `run_stream()` 同步流式方法已在 Phase 1.5 完整实现（含 delta 累积逻辑）。
> Phase 2 任务聚焦于：异步接口实现、OrchestratorAgent 新增、on_tool_error 回调补充。

> ⚠️ **Phase 编号说明**: 本文档中的"Phase 1–6"指任务执行阶段（Setup → Foundational → US1 → US3 → US2 → Polish），与项目开发阶段（Phase 1 / Phase 1.5 / Phase 2 / Phase 3 / Phase 4）是独立的编号体系，请勿混淆。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可与其他 [P] 任务并行执行（不同文件，无依赖）
- **[Story]**: 所属用户故事（US1/US2/US3）

---

## Phase 1: Setup（项目配置）

**Purpose**: 为异步测试添加测试工具依赖

- [X] T001 在 `pyproject.toml` 中添加 `pytest-asyncio>=0.23` 到 `[project.optional-dependencies] dev`，并在 `[tool.pytest.ini_options]` 添加 `asyncio_mode = "auto"`

---

## Phase 2: Foundational（阻塞性基础层）

**Purpose**: 所有用户故事均依赖的基础 Schema、异常类、回调接口和 LLMClient 异步实现

**⚠️ CRITICAL**: 任何用户故事任务开始前，本阶段必须全部完成

- [X] T002 [P] 在 `myreactagent/exceptions.py` 中追加 `AllSubAgentsFailed(RuntimeError)` 和 `OrchestratorDepthError(RuntimeError)` 两个异常类（携带 `errors: list[str]` 和深度信息）
- [X] T003 [P] 新建 `myreactagent/schemas/subtask.py`，定义 `SubTaskResult(BaseModel)`，包含 `agent_id / task / output / success / error` 字段及状态约束
- [X] T004 [P] 在 `myreactagent/schemas/tools.py` 的 `ToolResult` 中新增 `exception_raised: bool = False` 字段（用于区分工具异常与正常失败返回）
- [X] T005 [P] 在 `myreactagent/callbacks/base.py` 的 `BaseCallbackHandler` 中新增 `on_tool_error(self, event: CallbackEvent) -> None` 空方法（DI-003）
- [X] T006 [P] 在 `myreactagent/llm/client.py` 中实现 `achat()` 和 `achat_stream()` 两个异步方法：openai 后端使用懒加载 `_async_openai_client` property（`openai.AsyncOpenAI`）；litellm 后端使用 `litellm.acompletion()`；替换原有 `NotImplementedError` 存根
- [X] T007 在 `myreactagent/agent/react.py` 的 `_execute_tool_calls()` 方法末尾追加逻辑：当 `result.exception_raised is True` 时，在 `on_tool_end` 之后额外 `_emit("on_tool_error", ...)` 事件（依赖 T004、T005）
- [X] T008 新建 `tests/unit/test_async_llm_client.py`，包含 5 个单元测试：mock AsyncOpenAI 验证 `achat()` openai 后端 · mock `litellm.acompletion` 验证 `achat()` litellm 后端 · openai 流式 async generator · litellm 流式空 choices 过滤 · litellm 未安装时仍抛 `LiteLLMNotInstalledError`（依赖 T006）

**Checkpoint**: LLMClient 异步方法就绪，Schema 扩展完成 → 用户故事实现可以开始
> 回归验证: `pytest tests/unit/ -v` — Phase 1 全部 100 个单元测试必须继续通过（SC-004）

---

## Phase 3: User Story 1 — 实时流式输出（Priority: P1）🎯 MVP

**Goal**: 提供 `arun_stream()` 异步流式接口，同时验证 `on_tool_error` 回调在流式路径中正确触发，完成流式示例脚本

**Independent Test**: 创建 `ReactAgent`，调用 `async for token in agent.arun_stream("介绍Python")`，验证 token 逐步到达（首 token 在模型完整返回前）；工具调用期间不 yield；所有回调事件与 `run_stream()` 一致

- [X] T009 [US1] 在 `myreactagent/agent/react.py` 中新增 `_execute_tool_calls_async()` 私有 async 方法：通过 `asyncio.get_running_loop().run_in_executor(None, ...)` 包装同步工具执行，包含 `on_tool_start` / `on_tool_end` / `on_tool_error` 事件触发（依赖 T007）
- [X] T010 [US1] 在 `myreactagent/agent/react.py` 中新增 `arun_stream()` async generator 方法：逻辑与 `run_stream()` 完全平行，调用 `achat_stream()` 消费异步流，工具调用期间不 yield（依赖 T009、T006）
- [X] T011 [P] [US1] 新建 `tests/unit/test_async_agent.py`，包含 US1 测试：`test_arun_stream_yields_tokens`（mock achat_stream，验证 yield 序列）· `test_arun_stream_with_tool_calls`（工具调用期间不 yield）· `test_on_tool_error_emitted_in_sync_path`（run_stream 路径，exception_raised=True 时触发 on_tool_error）· `test_on_tool_error_emitted_in_async_path`（arun_stream 路径）（依赖 T010）
- [X] T012 [P] [US1] 新建 `examples/03_streaming_agent.py`：演示 `run_stream()` 同步流式和 `arun_stream()` 异步流式两种模式，含工具调用场景，终端逐字实时显示（Phase 2 完成标志之一）（依赖 T010）

**Checkpoint**: `arun_stream()` 就绪，`examples/03_streaming_agent.py` 可运行 → US1 独立验收通过
> 回归验证: `pytest tests/unit/ -v` — 确认 `run_stream()` / `run()` 同步路径行为未受影响

---

## Phase 4: User Story 3 — 异步接口（Priority: P2）

> **执行顺序说明**: 规范（spec.md）中 US2（多 Agent 编排）排在 US3（异步接口）之前，但任务执行顺序为 **US3 先于 US2**。原因：OrchestratorAgent（US2）依赖 `arun()`（US3），US3 是 US2 的技术前置。
>
> **范围说明**: `arun_stream()` 已在 Phase 3（US1，T010）实现。本阶段（US3）专注于 `arun()` 非流式接口和 `_set_system_prompt_temporarily()` contextmanager，不重复实现流式部分。

**Goal**: 提供 `arun()` 异步非流式接口，以及 `_set_system_prompt_temporarily()` contextmanager（串行 Orchestrator 所需）

**Independent Test**: 在 `asyncio.run()` 中调用 `await agent.arun("1+2")`，返回正确字符串；`asyncio.gather()` 并发两个 `arun()` 调用，总耗时接近最慢的单次调用时间（而非两者之和）

- [X] T013 [US3] 在 `myreactagent/agent/react.py` 中新增 `arun()` async 方法：逻辑与 `run()` 完全平行，调用 `achat()` 和 `_execute_tool_calls_async()`，包含完整回调链和安全兜底（依赖 T009、T006）
- [X] T014 [US2] 在 `myreactagent/agent/react.py` 中新增 `_set_system_prompt_temporarily()` contextmanager：保存并恢复 `self.system_prompt` 和 `self._memory._messages` 中的系统消息，用 `try/finally` 保证异常时也能恢复（供 OrchestratorAgent 串行模式使用）
- [X] T015 [US3] 在 `tests/unit/test_async_agent.py` 中追加 US3 测试：`test_arun_returns_string`（mock achat，验证返回字符串）· `test_arun_with_tool_calls`（CONTINUE→STOP 路径）· `test_arun_callbacks_consistent_with_run`（事件类型和顺序验证）· `test_arun_safety_net`（max_iterations 兜底）· `test_asyncio_gather_isolation`（两个独立 Agent 并发，结果互不干扰）· `test_set_system_prompt_temporarily_restores`（正常路径）· `test_set_system_prompt_temporarily_restores_on_exception`（异常路径恢复）（依赖 T013、T014）

**Checkpoint**: `arun()` 和 `_set_system_prompt_temporarily()` 就绪 → US3 独立验收通过，US2 可以开始
> 回归验证: `pytest tests/unit/ -v` — 确认 `run()` / `run_stream()` / `arun_stream()` 所有路径测试全部通过

---

## Phase 5: User Story 2 — 多 Agent 任务编排（Priority: P2）

**Goal**: 完整的 `OrchestratorAgent` 实现：并行/串行两种模式，子 Agent 隔离，失败处理，汇总 LLM，流式汇总接口

**Independent Test**: 创建 `OrchestratorAgent(tasks=[{agent_a, "查天气"}, {agent_b, "查股价"}])`，调用 `run("综合回答")`，验证两个子 Agent 并行执行后结果被正确汇总；一个失败时汇总答案中包含失败说明；全部失败时抛出 `AllSubAgentsFailed`

- [X] T016a [US2] 新建 `myreactagent/agent/orchestrator.py`，创建 `OrchestratorAgent` 类骨架：`__init__` 实现构造参数验证（tasks 字典结构校验，`_depth >= max_depth` 时抛 `OrchestratorDepthError`）、`_build_summary_context()` 辅助函数（将 SubTaskResult 列表格式化为汇总上下文字符串）、`_build_prior_injection()` 辅助函数（注入前置任务输出，超 2000 字符截断加 `...[已截断]`）（依赖 T002、T003、T006）
- [X] T016b [US2] 在 `myreactagent/agent/orchestrator.py` 中实现并行执行核心：`_run_sub_agent()` 单子 Agent 异步执行（`asyncio.wait_for` 超时 + 异常捕获 → `SubTaskResult(success=False)`）· `_run_parallel_async()` 通过 `asyncio.gather(return_exceptions=True)` 并发执行所有子 Agent · `run()` 同步包装（`asyncio.run(_run_async())`）（依赖 T016a、T013）
- [X] T016c [US2] 在 `myreactagent/agent/orchestrator.py` 中实现串行模式：`_run_serial_async()` 顺序遍历任务，通过 `_set_system_prompt_temporarily()` 临时注入前置任务输出（`_build_prior_injection()` 截断），每个子 Agent 执行后传递结果给下一个（依赖 T016b、T014）
- [X] T016d [US2] 在 `myreactagent/agent/orchestrator.py` 中实现汇总层：`_summarize()` 异步调用汇总 LLM（`achat()`）生成最终答案 · `_summarize_stream()` 流式调用（`achat_stream()`）· `run_stream()` 阻塞收集所有子 Agent 结果后流式 yield 汇总 token · 全部子 Agent 失败时在 `run()` / `run_stream()` 中抛出 `AllSubAgentsFailed`（依赖 T016c、T006）
- [X] T017 [P] [US2] 新建 `tests/unit/test_orchestrator.py`，包含 10 个单元测试：`test_parallel_gathers_results`（mock arun，验证 gather）· `test_parallel_one_failure`（部分失败，汇总包含错误说明）· `test_parallel_all_failure_raises`（AllSubAgentsFailed）· `test_serial_injects_prior_output`（_set_system_prompt_temporarily 被调用）· `test_serial_prompt_restored_after_run`（恢复原始 system_prompt）· `test_serial_prior_truncation`（>2000字符截断）· `test_timeout_yields_failure`（asyncio.TimeoutError → SubTaskResult(success=False)）· `test_run_stream_yields_tokens`（汇总阶段 yield）· `test_depth_limit_raises`（_depth >= max_depth）· `test_sub_agent_history_isolation`（各子 Agent memory 独立）（依赖 T016d）
- [X] T018 [P] [US2] 新建 `examples/04_multi_agent.py`：演示 OrchestratorAgent 并行模式（2 个子 Agent 分别使用不同工具）和串行模式（任务依赖上下文传递），流式汇总输出（Phase 2 完成标志之一）（依赖 T016d）

**Checkpoint**: `OrchestratorAgent` 就绪，`examples/04_multi_agent.py` 可运行 → US2 独立验收通过

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: 公开导出、集成测试、完成 Phase 2 所有验收标志

- [X] T019 [P] 在 `myreactagent/__init__.py` 的 `__all__` 中追加导出：`OrchestratorAgent`（from `myreactagent.agent.orchestrator`）、`AllSubAgentsFailed`、`OrchestratorDepthError`（from `myreactagent.exceptions`）、`SubTaskResult`（from `myreactagent.schemas.subtask`）
- [X] T020 新建 `tests/integration/test_phase2.py`：Phase 2 集成测试（`RUN_INTEGRATION_TESTS=1` 环境变量门控，`@pytest.mark.integration`），覆盖：`run_stream()` 首 token 计时（SC-001）· `arun()` 与 `run()` 结果一致（SC-002）· OrchestratorAgent 并行总耗时 ≤ 最慢子 Agent × 1.5（SC-003）· `run_stream()` 首 token 在汇总 LLM 完整返回前到达（SC-008）

---

## Dependencies & Execution Order

### Phase 依赖关系

```
Phase 1 (Setup)
  └─► Phase 2 (Foundational) — T002~T008 中 T002-T006 可并行，T007 依赖 T004+T005，T008 依赖 T006
        └─► Phase 3 (US1) — T009 依赖 T007+T006；T011,T012 可在 T010 后并行
              └─► Phase 4 (US3) — T013 依赖 T009；T014 独立（US2 前置）；T015 依赖 T013+T014
                    └─► Phase 5 (US2) — T016a 依赖 T002+T003+T006
                                       T016b 依赖 T016a+T013
                                       T016c 依赖 T016b+T014
                                       T016d 依赖 T016c+T006
                                       T017,T018 可在 T016d 后并行
                          └─► Phase 6 (Polish) — T019 可在 T016d 后并行；T020 依赖全部
```

### User Story 依赖关系

- **US1 (P1)**: 依赖 Foundational 完成（T002-T008）；不依赖 US3 / US2
- **US3 (P2)**: 依赖 Foundational 完成 + US1 的 `_execute_tool_calls_async()`（T009）
- **US2 (P2)**: 依赖 US3 完成（`arun()` + `_set_system_prompt_temporarily()`）

### Phase 2 内部并行机会

```bash
# T002-T006 可同时提交（不同文件）：
myreactagent/exceptions.py          # T002
myreactagent/schemas/subtask.py     # T003
myreactagent/schemas/tools.py       # T004
myreactagent/callbacks/base.py      # T005
myreactagent/llm/client.py          # T006

# Phase 3 完成后，T011 和 T012 可同时进行：
tests/unit/test_async_agent.py      # T011
examples/03_streaming_agent.py      # T012

# Phase 5 完成后，T017 和 T018 可同时进行：
tests/unit/test_orchestrator.py     # T017
examples/04_multi_agent.py          # T018
```

### react.py 修改顺序（同一文件，必须顺序提交）

```
T007 → _execute_tool_calls() 追加 on_tool_error 触发
T009 → 新增 _execute_tool_calls_async()
T010 → 新增 arun_stream()
T013 → 新增 arun()
T014 → 新增 _set_system_prompt_temporarily()  [US2 所需，虽归于 Phase 4 但服务于 US2]
```

---

## Parallel Examples

### Phase 2 并行执行

```bash
# 同时提交（不同文件，零依赖）：
T002: exceptions.py - AllSubAgentsFailed + OrchestratorDepthError
T003: schemas/subtask.py - SubTaskResult 模型
T004: schemas/tools.py - exception_raised 字段
T005: callbacks/base.py - on_tool_error 方法
T006: llm/client.py - achat / achat_stream 实现
```

### Phase 3 结束后并行

```bash
# T010 完成后，同时进行：
T011: tests/unit/test_async_agent.py - US1 流式测试
T012: examples/03_streaming_agent.py - 流式演示脚本
```

### Phase 5 结束后并行

```bash
# T016d 完成后，同时进行：
T017: tests/unit/test_orchestrator.py - Orchestrator 测试
T018: examples/04_multi_agent.py - 多 Agent 演示脚本
```

---

## Implementation Strategy

### MVP First（仅完成 US1）

1. 完成 Phase 1: Setup（T001）
2. 完成 Phase 2: Foundational（T002-T008）
3. 完成 Phase 3: US1（T009-T012）
4. **STOP & VALIDATE**: `examples/03_streaming_agent.py` 运行成功 → `arun_stream()` 验收通过
5. 此时 Phase 1 + 1.5 + US1 构成可交付的流式输出框架

### Incremental Delivery

1. Setup + Foundational → 异步基础设施就绪
2. US1 完成 → 流式示例可演示（首个可交付里程碑）
3. US3 完成 → `arun()` 提供完整异步接口
4. US2 完成 → 多 Agent 编排示例可演示（Phase 2 完成标志）
5. Polish → `__init__.py` 导出、集成测试补全

### Phase 2 完成验收标准

- [X] `pytest tests/ -v` 全部通过（Phase 1 原有 100 个 + Phase 2 新增测试）
- [X] `examples/03_streaming_agent.py` 终端逐字显示回答（SC-006）
- [X] `examples/04_multi_agent.py` 展示双 Agent 协作综合答案（SC-007）
- [ ] `run_stream()` / `arun_stream()` 首 token 时间 ≤ 非流式的 20%（SC-001，集成测试）
- [ ] OrchestratorAgent 并行总耗时 ≤ 最慢子 Agent × 1.5（SC-003，集成测试）

---

## Notes

- `[P]` 任务 = 不同文件、无相互依赖，可以同一 PR 中并行开发
- `[Story]` 标签映射到 spec.md 中的具体用户故事，确保可追溯性
- `react.py` 的 5 次修改（T007, T009, T010, T013, T014）必须顺序提交，每次为新增独立方法
- `test_async_agent.py` 分两次提交：T011（US1 测试）→ T015（US3 追加测试），保持文件追加语义
- Phase 1 原有 100 个单元测试在所有修改后必须继续通过（SC-004）
- 每次完成后运行 `pytest tests/unit/ -v` 验证无回归
