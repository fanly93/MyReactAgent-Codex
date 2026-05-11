# Feature Specification: 流式响应 + 多 Agent 编排

**Feature Branch**: `003-async-multi-agent`
**Created**: 2026-05-11
**Status**: Completed (2026-05-11)
**Input**: Phase 2 — 在 Phase 1 同步 ReAct Agent 基础上，新增流式响应与多 Agent 编排两大能力

---

## 背景

Phase 1 的 ReactAgent 仅支持同步阻塞式调用：`run()` 等待模型完整生成后一次性返回结果，无法实时显示进度；且单个 Agent 无法将复杂任务分解后交由多个 Agent 并行处理。Phase 2 解决这两个核心瓶颈，为生产级 Agent 应用奠基。

---

## User Scenarios & Testing

### User Story 1 — 实时流式输出（Priority: P1）

开发者希望在终端或 Web 界面中看到 Agent 的回答逐字输出，而不是等待完整响应后才显示，提升交互体验和响应感。

**Why this priority**: 流式输出是现代 AI 产品的基础体验要求，独立于多 Agent 功能，可单独交付验证。

**Independent Test**: 创建 `ReactAgent`，调用 `run_stream("介绍一下自己")`，验证每次 yield 的 token 逐步拼成完整答案，第一个 token 在模型完整返回之前已到达调用方。

**Acceptance Scenarios**:

1. **Given** 开发者创建 `ReactAgent(model="gpt-4o-mini")`，**When** 调用 `run_stream("用50字介绍Python")`，**Then** 方法返回一个迭代器，调用方可通过 `for token in agent.run_stream(...)` 逐步接收文字片段，所有片段拼接后等于完整答案
2. **Given** `run_stream()` 过程中需要调用工具，**When** 工具调用发生，**Then** 工具执行期间调用方不收到 token（等待工具结果），工具返回后继续 yield 后续 token，最终完整答案正确
3. **Given** 调用方使用 `run_stream()`，**When** Agent 完成一次完整响应，**Then** 7 类回调事件（`on_llm_start`、`on_llm_end`、`on_tool_start`、`on_tool_end` 等）与同步 `run()` 触发顺序一致
4. **Given** 开发者使用异步上下文，**When** 调用 `async for token in agent.arun_stream(...)`，**Then** 等价于同步版本但以协程方式执行，可与其他 async 任务并发运行

---

### User Story 2 — 多 Agent 任务编排（Priority: P2）

开发者希望将一个复杂任务分解为多个子任务，由多个 ReactAgent 并行或串行处理，Orchestrator 汇总结果后生成最终答案，而无需开发者手动管理每个 Agent 的生命周期。

**Why this priority**: 多 Agent 编排依赖流式基础设施（async），且复杂度更高；先交付 US1 可独立验证，US2 在其基础上扩展。

**Independent Test**: 创建 `OrchestratorAgent`，分配给它 2 个子任务（分别调用不同工具），验证两个子任务并行执行后结果被正确汇总并生成一致的最终答案。

**Acceptance Scenarios**:

1. **Given** 开发者创建 `OrchestratorAgent(tasks=[{"agent": agent_a, "task": "用工具A查天气"}, {"agent": agent_b, "task": "用工具B查股价"}])`，**When** 调用 `run("综合以上信息回答用户问题")`，**Then** agent_a 和 agent_b 并行执行各自的 ReAct 循环，Orchestrator 收到两者结果后生成综合答案
2. **Given** 多个子 Agent 并行执行，**When** 其中一个子 Agent 失败（工具异常），**Then** 其他子 Agent 不受影响继续执行，Orchestrator 在最终答案中说明该子任务的失败情况
3. **Given** 开发者需要串行编排，**When** 子任务间存在依赖（任务 B 需要任务 A 的结果），**Then** Orchestrator 可配置串行执行模式，任务 A 完成后将结果作为上下文传入任务 B
4. **Given** 每个子 Agent 独立运行，**When** 多个子 Agent 同时处理不同任务，**Then** 各子 Agent 的对话历史完全隔离，互不干扰，Orchestrator 的历史不包含子 Agent 的中间步骤

---

### User Story 3 — 异步接口（Priority: P2）

开发者在异步应用（如 FastAPI、异步脚本）中使用 ReactAgent 时，希望通过原生 `async/await` 语法调用，与同步版本接口对称，无需额外适配。

**Why this priority**: 异步接口是多 Agent 并行执行的底层依赖，US2 的并行能力基于此实现；同时也是独立的用户需求。

**Independent Test**: 在 `asyncio.run()` 中调用 `await agent.arun("计算 1+2")`，验证返回正确答案且不阻塞事件循环。

**Acceptance Scenarios**:

1. **Given** 开发者在异步上下文中，**When** 调用 `result = await agent.arun("你好")`，**Then** 返回与同步 `run()` 相同结构的字符串结果
2. **Given** 开发者在异步上下文中，**When** 调用 `async for token in agent.arun_stream("介绍自己")`，**Then** 逐步收到 token，行为与同步 `run_stream()` 完全一致
3. **Given** 多个 `arun()` 调用同时发起（`asyncio.gather`），**When** 并发执行，**Then** 各 Agent 实例独立运行，结果互不干扰，总耗时接近单次最长调用时间（并行效益）

---

### Edge Cases

- `run_stream()` 调用途中调用方提前退出迭代（`break`）时，资源（HTTP 连接）应被正确释放，不造成泄漏
- 流式响应中工具调用的 delta 分片（`tool_calls` delta）可能跨多个 chunk 传入，框架必须正确累积后再执行工具
- 子 Agent 执行超时（超过配置的 `timeout` 秒数）时，Orchestrator 应取消该任务并以超时错误标记，不阻塞整体流程
- OrchestratorAgent 本身也可以作为另一个 OrchestratorAgent 的子 Agent（嵌套编排），但默认限制嵌套深度为 3 层，超出时抛出明确错误
- 串行模式下，前置任务的输出通过**临时追加到后置子 Agent 的 `system_prompt`** 传递（非永久修改 Agent 实例），追加格式为 `"\n\n## 前置任务结果\n{prior_output}"`；单次运行结束后恢复原始 `system_prompt`，避免子 Agent 实例复用时状态污染；`prior_output` 超过 2000 字符时从末尾截断并附加 `"...[已截断]"` 提示

---

## Requirements

### Functional Requirements

- **FR-001**: ReactAgent MUST 新增 `run_stream()` 同步方法，返回字符串 token 的迭代器，调用方可逐步接收文字片段
- **FR-002**: ReactAgent MUST 新增 `arun()` 异步方法，行为与同步 `run()` 完全等价，返回最终答案字符串
- **FR-003**: ReactAgent MUST 新增 `arun_stream()` 异步方法，返回字符串 token 的异步迭代器
- **FR-004**: LLMClient MUST 实现 `achat()` 和 `achat_stream()` 异步方法（替换 Phase 1.5 的 `NotImplementedError` 存根），分别对应非流式和流式异步调用，openai 和 litellm 两条路径均需实现
- **FR-005**: 流式工具调用中，框架 MUST 正确累积跨 chunk 的 `tool_calls` delta 片段，完整重组后再执行工具，不丢失任何参数片段
- **FR-006**: 新增 `OrchestratorAgent`，接受 `tasks` 列表（每项为 `{"agent": ReactAgent实例, "task": str}` 配对），MUST 支持并行模式（默认）和串行模式（可配置）两种执行策略；每个子 Agent 按其对应的 `task` 字符串作为用户问题执行独立 ReAct 循环
- **FR-007**: OrchestratorAgent MUST 将每个子 Agent 的执行结果汇总后，调用自身的 LLM 生成一份统一的最终答案；MUST 同时提供 `run()` 同步非流式和 `run_stream()` 同步流式两个接口，`run_stream()` 在汇总 LLM 调用阶段逐 token yield 最终答案
- **FR-008**: 子 Agent 执行失败（异常或超时）时，OrchestratorAgent MUST 记录失败信息并继续处理其他子 Agent，不整体崩溃；若**所有**子 Agent 全部失败，MUST 抛出 `AllSubAgentsFailed(errors: list[str])` 异常，`errors` 包含每个子 Agent 的失败原因，不调用汇总 LLM
- **FR-009**: 各子 Agent 的对话历史 MUST 与 Orchestrator 及其他子 Agent 完全隔离，不共享状态
- **FR-010**: `run_stream()` / `arun_stream()` 过程中产生的所有回调事件 MUST 与同步 `run()` 的事件类型和触发顺序一致
- **FR-011**: 所有新增的 async 接口 MUST 与对应同步接口使用相同的参数签名（`messages`、`tools`、`system_prompt` 等）
- **FR-012**: 框架 MUST 对 `on_tool_error` 场景进行明确处理：工具执行抛出异常时，触发独立的 `on_tool_error` 回调事件（区别于 `on_tool_end(success=False)`），使 Orchestrator 可精确监听子 Agent 工具失败（DI-003 实现）

### Key Entities

- **ReactAgent**：现有核心 Agent，新增 `run_stream()`、`arun()`、`arun_stream()` 三个方法
- **OrchestratorAgent**：新增编排层 Agent，接受 `tasks=[{"agent": ReactAgent, "task": str}]` 配对列表，负责按配置策略分发任务并汇总结果
- **StreamToken**：流式输出的最小单元，为字符串片段
- **SubTaskResult**：子 Agent 执行结果封装，含 `agent_id`、`output`、`success`、`error` 字段
- **AllSubAgentsFailed**：新增异常类，继承 `RuntimeError`，所有子 Agent 全部失败时由 OrchestratorAgent 抛出，`errors` 属性包含各子 Agent 失败原因列表
- **LLMClient**：现有 LLM 调用层，新增 async 方法实现（替换存根）

---

## Success Criteria

### Measurable Outcomes

- **SC-001**: `run_stream()` 首个 token 到达调用方的时间不超过非流式 `run()` 的 20%（即在模型完整输出前显著提前），通过集成测试计时验证
- **SC-002**: `run_stream()` 与 `run()` 对相同 prompt 的最终拼接结果语义等价（集成测试对比验证）
- **SC-003**: `OrchestratorAgent` 并行执行 N 个子 Agent 的总时间不超过最慢子 Agent 耗时的 150%（并行效益可量化），通过集成测试验证
- **SC-004**: 所有 Phase 1 现有单元测试（100 个）在引入 async 后继续全部通过，无需修改
- **SC-005**: 新增单元测试覆盖：流式 token 累积、工具 delta 重组、Orchestrator 并行/串行模式、子 Agent 隔离、`on_tool_error` 回调，测试通过率 100%
- **SC-006**: `examples/03_streaming_agent.py` 可在终端实时逐字显示 Agent 回答（手动验收）
- **SC-007**: `examples/04_multi_agent.py` 展示 OrchestratorAgent 调度 2 个子 Agent 协作完成任务，输出包含两个子任务的综合答案（手动验收）
- **SC-008**: `OrchestratorAgent.run_stream()` 在汇总阶段逐 token yield，首个 token 在子 Agent 全部完成后、汇总 LLM 完整返回前到达调用方（集成测试验证）

---

## Assumptions

- Phase 1 的同步 `run()` 接口签名和行为不变，向后完全兼容；`run_stream()` 是新增方法，不替换 `run()`
- `run_stream()` 采用同步生成器（`yield`）实现，`arun_stream()` 采用异步生成器（`async yield`）实现；调用方自行选择适合的接口
- OrchestratorAgent 使用 `asyncio` 并发原语实现并行执行；在同步上下文中通过 `asyncio.run()` 包装运行
- 子 Agent 超时配置默认值为 60 秒，可在构造时通过 `timeout` 参数覆盖
- 嵌套 OrchestratorAgent 最大深度为 3 层，超出时框架抛出 `OrchestratorDepthError`
- 流式工具调用的 delta 累积逻辑参考 Phase 1 已有的非流式工具调用解析路径，仅扩展为支持分片累积
- `on_tool_error` 是对现有 `on_tool_end(success=False)` 的补充而非替代；两者均触发，保持向后兼容
- LLMClient 的 async 方法基于 litellm 的 `acompletion()` 和 openai SDK 的 `async` 接口实现，不引入新的 HTTP 库

---

## Clarifications

### Session 2026-05-11

- Q: `run_stream()` 工具调用期间是否 yield 任何内容（如进度提示）？→ A: 否，工具执行期间调用方不收到 token，恢复文字生成后继续 yield，工具调用通过回调事件通知
- Q: OrchestratorAgent 的子任务如何定义——由 LLM 自动分解还是开发者手动指定？→ A: 开发者手动通过 `tasks=[{"agent": ReactAgent实例, "task": str}]` 配对指定，每个 Agent 与其任务描述绑定；LLM 自动分解为 Phase 4 能力
- Q: `on_tool_error` 与 `on_tool_end(success=False)` 是否同时触发？→ A: 是，两者均触发；`on_tool_error` 新增独立事件，`on_tool_end` 保留向后兼容
- Q: OrchestratorAgent 构造接口形式？→ A: Option C — `tasks=[{"agent": ReactAgent实例, "task": str}]` 配对列表；开发者完全控制每个 Agent 配置与对应任务，LLM 自动分解留 Phase 4
- Q: OrchestratorAgent 是否支持流式输出 `run_stream()`？→ A: 是（Option A）；汇总 LLM 调用阶段逐 token yield 最终答案，子 Agent 执行阶段不 yield
- Q: 串行模式下前置任务输出如何传递给后置子 Agent？→ A: Option B — 临时追加到后置子 Agent 的 `system_prompt`（格式：`"\n\n## 前置任务结果\n{prior_output}"`），单次运行后恢复原始值，防止实例复用污染；超 2000 字符截断
- Q: 所有子 Agent 全部失败时 Orchestrator 如何响应？→ A: Option B — 抛出 `AllSubAgentsFailed(errors: list[str])` 异常，不调用汇总 LLM，调用方可精确捕获处理
