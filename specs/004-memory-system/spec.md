# Feature Specification: Agent Memory System（Phase 3）

**Feature Branch**: `004-memory-system`  
**Created**: 2026-05-12  
**Status**: Ready for Implementation

---

## Clarifications

### Session 2026-05-12

- Q: 长期记忆归档（add_session）的触发方式是自动、手动还是双模式？ → A: 双模式——默认每次 `ReactAgent.run()` 完成后自动归档，开发者可通过 `auto_archive=False` 禁用
- Q: 向量嵌入 API 调用运行时失败时的降级策略？ → A: 参照 hermes-agent 模式——在 MemoryService 层内部就地捕获异常，I/O 层可选指数退避短暂重试，最终失败时记录 warning 日志并返回空结果静默跳过，Agent 主链路不感知失败
- Q: 记忆操作是否接入现有 Callback 系统发出可观测事件？ → A: 是，新增最小事件集：`on_memory_search_start/end`（含检索耗时）、`on_memory_add`（归档完成），失败时发出 warning 级别事件；Callback 纯观测，不参与控制流
- Q: `session_id` 的生命周期与 `ReactAgent.run()` 的关系？ → A: 每次 `run()` 的 `run_id` 同时作为长期记忆归档的 session 标识（遵循宪法 VII：`session_id` = Agent 实例级，`run_id` = 单次 run() 级）；调用方可通过 `run()` 的 `run_session_id` 参数显式传入，`None` 时自动复用当次 `run_id`；`run()` 完成后归档本次消息到长期记忆

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 — 上下文窗口智能管理（Priority: P1）

作为使用 MyReactAgent 的开发者，我需要 Agent 能够在不超出模型令牌限制的前提下自动管理对话历史，而无需手动计算和截断——尤其在中文内容和包含大量工具调用的场景下，现有的"字符数近似 token"方案误差过大，已导致实际部署中偶发溢出错误。

**Why this priority**: 这是 Phase 3 最基础的可靠性提升。当前字符数近似方案在中文场景误差约 2-3 倍，导致历史管理不可控；工具输出（尤其是大型 JSON/代码块）同样缺乏精确截断，使得单次工具调用就可能耗尽剩余上下文窗口。修复这两个延迟项（DI-001、DI-002）是所有后续 Memory 能力的基础。

**Independent Test**: 构造一个超过模型上下文窗口的超长对话（含至少 5 轮工具调用），验证 Agent 在不报 token overflow 错误的前提下正常完成任务，且工具调用与工具结果消息始终成对保留。

**Acceptance Scenarios**:

1. **Given** 一个包含 30 轮对话（含多次工具调用）的会话历史，**When** Agent 被触发执行，**Then** 发送给模型的消息总 token 数不超过配置的最大值，且系统提示、最近 N 轮对话和所有工具调用-结果原子对完整保留
2. **Given** 对话历史超过 token 上限且开启了摘要压缩，**When** 系统执行截断，**Then** 保护区以外的中间历史被替换为一条摘要消息，最近 N 条消息完整保留，系统提示不变
3. **Given** 某工具返回超过单工具 token 阈值的超长内容（如完整 API 响应），**When** Agent 处理工具输出，**Then** 超出部分被截断并在内容末附加说明文字，不影响后续工具调用或最终答案
4. **Given** 截断时工具调用消息对（assistant 发出的调用 + tool 角色的响应）恰好跨越截断边界，**When** 系统执行截断，**Then** 该原子对整体保留或整体丢弃，禁止出现孤立的调用或孤立的结果

---

### User Story 2 — 跨会话长期记忆（Priority: P2）

作为使用 MyReactAgent 的开发者，我需要 Agent 能够将完成的会话关键信息归档为长期记忆，并在新会话启动时自动检索与当前任务语义相关的历史片段注入上下文，使 Agent 在多个独立会话中表现出"记住用户"的连续性。

**Why this priority**: 没有长期记忆，每次对话都从零开始；用户必须反复提供相同的背景信息。长期记忆是 Agent 从单次任务工具升级为持续知识助手的关键。

**Independent Test**: 在第一次会话中告知 Agent 某项用户偏好（如"我的代码风格是 Google Python Guide"），会话结束。在第二次全新会话中，Agent 无需用户重复，自动在回答中体现对该偏好的了解。

**Acceptance Scenarios**:

1. **Given** 一次对话会话完成且 `auto_archive=True`（默认），**When** Agent `run()` 返回，**Then** 该会话内容被框架自动持久化存储，关联到指定的用户标识和会话标识；若 `auto_archive=False`，开发者可手动调用归档接口
2. **Given** 新会话启动且历史记忆库中存在相关内容，**When** 用户发出第一条消息，**Then** 框架自动检索语义最相关的前 K 条历史记忆并将其注入 Agent 的系统上下文，用户无感知
3. **Given** 多个不同用户共享同一 Agent 实例，**When** 各自发起会话并检索记忆，**Then** 检索结果严格限制在各自的用户标识范围内，零跨用户泄漏
4. **Given** 记忆库中无任何与当前任务相关的历史，**When** Agent 执行，**Then** 无任何错误或警告，Agent 正常运行（记忆注入步骤静默跳过）

---

### User Story 3 — Agent 主动记忆召回（Priority: P3）

作为使用 MyReactAgent 的开发者，我可以为 Agent 配置一个主动记忆召回工具，让 Agent 在推理循环中自主决定"何时需要查询历史记忆"，以自然语言描述查询意图并获取相关历史片段。

**Why this priority**: 自动预取注入（P2）使用固定策略，适合大多数通用场景；但对于需要在任务执行中途动态决策"我现在需要查什么历史"的复杂 Agent，工具式主动召回提供了更高精度的控制。

**Independent Test**: 构造场景——历史记忆库中存有某项特定配置，新会话中用户问"上次那个配置还有效吗"但不提供细节。验证 Agent 主动调用召回工具、查到对应记忆并给出正确答案。

**Acceptance Scenarios**:

1. **Given** Agent 工具列表中包含记忆召回工具，**When** Agent 推理判断需要查询历史，**Then** Agent 自主调用召回工具并将结果纳入后续推理
2. **Given** 召回工具收到自然语言查询，**When** 记忆库中存在相关历史，**Then** 返回语义最相关的前 K 条历史片段，结果按相关度排序

---

### Edge Cases

- 当记忆库为空时，预取注入步骤静默跳过，Agent 正常执行，无任何错误或性能损耗
- 当 `max_tokens` 配置值小于系统提示的 token 数时，框架抛出配置校验异常，而非静默截断系统提示
- 当长期记忆检索结果注入后导致总 token 仍超限时，优先保留记忆注入内容，对普通历史消息执行额外截断
- 当 system prompt、记忆注入块、工具调用原子对和最近 N 轮保护区自身已经超过 `max_tokens` 时，框架允许本次请求暂时超出 token 上限并发出 warning 事件；禁止为满足 token 上限而拆分保护区
- 工具调用-结果原子对在任何截断场景下必须整体保留或整体丢弃，不允许拆分
- 当摘要压缩的 LLM 调用失败时，系统回退到直接截断策略，不允许因压缩失败导致 Agent 执行中断
- 当未安装 `[chroma]` 向量存储可选依赖时，默认长期记忆服务使用关键词匹配；若调用方显式导入 `ChromaMemoryService`，框架输出带安装指引的 warning/异常提示
- 当向量嵌入 API 调用在运行时失败（网络超时、API Key 失效等）时，MemoryService 内部就地捕获异常，**最多重试 1 次（退避 1s）**，最终失败时记录 warning 日志并返回空结果；Agent 主链路不感知此失败（参照 hermes-agent `prefetch_all` 的非致命异常处理模式）
- 向量嵌入失败的重试逻辑在 MemoryService 内部处理，不通过 Callback 机制实现，以保持 Callback 系统的纯观测职责
- 当 `strategy="summarize"` 且摘要 LLM 调用失败时，本次截断**回退到 `sliding_window` 策略**；同时 `ContextSummarizer` 进入冷却期（默认 30s，通过 `cooldown_seconds` 构造参数可配置），冷却期内跳过摘要直接使用 `sliding_window`，冷却期结束后恢复尝试摘要；**策略本身不被重置**，下次触发时仍尝试摘要

---

## Requirements *(mandatory)*

### Functional Requirements

**短期记忆（上下文管理）：**

- **FR-001**: 系统 MUST 使用精确 token 计量（而非字符数估算）对会话历史消息计数，支持中英文混合及代码内容，计量误差 ≤ 5%
- **FR-002**: 系统 MUST 支持基于 token 数的上下文截断，`max_tokens` 参数与现有 `max_messages` 参数并存，任一条件满足时执行截断
- **FR-003**: 系统 MUST 在截断时保护工具调用原子对完整性：同一工具调用的请求消息和响应消息禁止被拆分到截断边界两侧
- **FR-004**: 系统 MUST 支持 LLM 摘要压缩模式（可选，开发者显式开启）：对保护区外的中间历史调用摘要模型生成单条摘要消息替代原始多条消息
- **FR-005**: 系统 MUST 支持工具输出 token 感知截断：超过可配置阈值的工具返回内容自动截断，附加截断说明文字
- **FR-006**: 系统 MUST 允许在工具定义层面覆盖全局截断阈值（工具级最大输出 token 参数）

**长期记忆（跨会话持久化）：**

- **FR-007**: 系统 MUST 提供长期记忆服务的统一抽象接口，包含：以用户标识和会话标识为键的归档操作、以用户标识和查询文本为输入的检索操作，以及按用户标识范围的删除操作；每次 `run()` 调用对应一个独立长期记忆归档 Session，使用该次调用的 `run_id` 或调用方传入的 `run_session_id` 作为归档键；系统默认在 `run()` 完成后自动归档本次 run 新增消息，开发者可通过 `auto_archive=False` 关闭
  - **异常处理**：MemoryService 的所有操作（归档、检索）MUST 在内部捕获外部服务异常（网络、API、存储层），失败时记录 warning 日志并返回空结果，禁止将异常传播到 Agent 主执行流程
- **FR-008**: 系统 MUST 提供开箱即用的内存实现（不依赖外部服务），满足开发调试场景；`InMemoryMemoryService._store` 的并发写入 MUST 使用 `asyncio.Lock` 保护，确保同一进程内多个并发 `run()` 调用的归档操作不会产生竞态条件
- **FR-009**: 系统 SHOULD 提供至少一个内置可选向量语义检索适配器（Phase 3 选择 ChromaDB 适配器），但长期记忆核心能力 MUST 只依赖 `BaseMemoryService` 抽象；开发者 MUST 能通过实现 `BaseMemoryService` 接入 FAISS、Milvus、Pinecone、Qdrant、pgvector、Redis、PostgreSQL 或任意自定义存储
- **FR-010**: 系统 MUST 在每次 Agent 推理循环启动前，自动将检索到的相关历史记忆注入系统上下文（被动预取模式）
- **FR-011**: 系统 MUST 在所有检索操作中严格限定用户标识过滤，禁止跨用户数据泄漏
- **FR-012**: 系统 MUST 提供可注册为 Agent 工具的记忆召回工具，支持 Agent 在推理循环中按需检索历史记忆（主动召回模式）

**集成与兼容性：**

- **FR-013**: 系统 MUST 支持在不配置任何记忆服务的情况下正常运行，此时 Agent 行为与 Phase 2 完全一致（零回归）；`RecallMemoryTool` 在 `memory_service=None` 时 MUST 返回结构化错误提示文本（如"记忆服务未配置，无法执行检索"），不抛出异常
- **FR-014**: 系统 MUST 允许开发者在 Agent 初始化时以依赖注入方式传入记忆服务，不使用时不引入任何运行时开销
- **FR-015**: 系统 MUST 通过现有 Callback 系统发出记忆操作的可观测事件，最小事件集包括：`on_memory_search_start`/`on_memory_search_end`（含检索耗时和结果数量）、`on_memory_add`（归档完成）；记忆操作失败时通过现有 `on_error` 发出 `warning=True` 的非致命事件；Callback 纯观测，不参与控制流

### Key Entities

- **ConversationMemory（会话记忆）**：Agent 实例级短期对话历史管理器，维护同一 Agent 对象内的有序消息列表，支持按 token 数或消息数截断，内置工具调用原子对保护；长期记忆归档以每次 `run()` 的新增消息切片为单位，使用该次调用的 `run_id` 或显式 `run_session_id` 作为长期记忆 `session_id`
- **MemoryEntry（记忆条目）**：归档到长期记忆库的单条历史片段，包含内容文本、关联的用户标识、会话标识、创建时间戳，以及可选的语义向量表示
- **MemoryService（记忆服务）**：长期记忆的存储与检索抽象，定义归档、检索和删除三个核心方法；框架核心只依赖 `BaseMemoryService`，不绑定任何具体向量数据库，具体实现可完全替换
- **TokenCounter（Token 计数器）**：对任意内容（纯文本、工具调用参数、工具输出）进行精确 token 计量的组件，为截断决策提供依据

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 超长会话可靠性——含 20 轮以上对话（含工具调用）的测试场景中，Agent 成功率达到 100%，不出现 token overflow 异常；**测试场景定义：20 轮对话中含至少 5 次工具调用，工具输出含中英文混合内容，单次工具输出不超过 2000 tokens**
- **SC-002**: Token 计量精度——精确计数结果与模型实际消耗的误差 ≤ 5%（对比当前字符估算方案的 200-300% 误差实现大幅改善）；**通过 `RUN_INTEGRATION_TESTS=1` 集成测试对比 tiktoken 计数与 OpenAI API 实际 `usage.total_tokens` 验证**
- **SC-003**: 跨会话记忆连贯性——`examples/02_memory_agent.py` 必须展示两次独立 `run()` 之间的偏好记忆召回；单元测试使用确定性 mock 验证 pre-loop 注入与 post-loop 归档路径，人工体验准确率作为后续生产评估指标，不作为 Phase 3 自动门控
- **SC-004**: 用户隔离零泄漏——多用户并发检索测试中，任何检索结果不包含其他用户的记忆条目，泄漏率 0%
- **SC-005**: 记忆系统延迟——不含向量检索的记忆操作（归档、预取注入）额外引入的延迟 ≤ 100ms / 轮（**生产监控指标**，通过运行时 Callback 事件 `on_memory_search_end.elapsed_ms` 观测，非单元测试验证目标）
- **SC-006**: 零回归——不配置记忆服务时，Phase 2 全部现有测试用例通过率 100%

---

## Assumptions

- Phase 2 已全面引入 async/await，长期记忆服务接口采用异步设计，与现有代码风格一致
- `ConversationMemory` 已在 `myreactagent/memory/conversation.py` 存在基础实现（消息数截断），Phase 3 在此基础上升级 token 计量逻辑，不重写核心架构
- 工具输出截断的代码切入点为 `myreactagent/tools/registry.py`，不影响工具定义和 Agent 逻辑
- Phase 3 长期记忆默认实现为零外部依赖的 `InMemoryMemoryService`；`ChromaMemoryService` 只是官方内置的可选 ChromaDB 适配器，用于演示和支持本地向量语义检索，不代表框架绑定 ChromaDB
- 用户标识（`user_id`）由调用方在创建 Agent 或会话时显式提供；框架不承担用户认证；若调用方未提供，使用字面量 `"anonymous"` 作为默认值；**多个使用默认值的 Agent 实例会共享同一 `"anonymous"` 隔离域下的记忆数据**，多用户生产场景下调用方 MUST 显式传入唯一 `user_id`
- Token 计数依赖通过 `pip install myreactagent[memory]` 安装；向量存储依赖通过 `pip install myreactagent[chroma]` 安装，不计入框架核心依赖；未安装 `[chroma]` 时使用 `InMemoryMemoryService` 关键词匹配实现
- 摘要压缩功能调用与 Agent 相同的 LLM 配置，会产生额外 API 调用费用；默认关闭，需开发者显式启用
- Phase 3 仅实现单进程内的记忆服务；分布式后端（Redis、PostgreSQL）为后续阶段目标
- Phase 3 内置的 `InMemoryMemoryService` 与 `ChromaMemoryService` 均必须实现 `delete()`；第三方 MemoryService 若不实现删除能力，必须在类文档中明确声明其合规限制
