# Pre-Implementation Gate Checklist: Agent Memory System（Phase 3）

**Purpose**: 实现前正式门控——验证安全隔离、接口契约、异常降级、数据生命周期四个高风险域的规范质量
**Created**: 2026-05-12
**Feature**: [spec.md](../spec.md) · [plan.md](../plan.md) · [tasks.md](../tasks.md)
**Scope**: 综合（安全 + 接口契约 + 降级容错 + 数据生命周期）
**Audience**: 实现者 PR 自查 + Reviewer 正式门控
**通过标准**: 所有项 [X] 后方可开始 `/speckit-implement`

---

## 安全与用户隔离（Security & User Isolation）

- [X] CHK001 - `user_id` 是否是唯一的跨用户隔离键？规范中是否明确说明不存在其他授权层（如 token、role），`user_id` 即全部安全边界？ [Completeness, Spec §FR-011]
- [X] CHK002 - 默认 `user_id="anonymous"` 的隔离语义是否已明确？多个使用默认值的 Agent 实例是否会共享彼此的记忆数据？ [Edge Case, Spec §Assumptions] <!-- 已修复 I1：Assumptions 新增"多实例共享 anonymous 隔离域"警告 -->
- [X] CHK003 - 规范是否定义了当 `user_id` 被提供为空字符串（非 None）时的行为？ `MemoryEntry` 校验可捕获，但 `search()` 入参的 empty string 是否有说明？ [Clarity, Spec §FR-011, Gap]
- [X] CHK004 - `ChromaMemoryService` 的 `user_id` 过滤是否明确要求硬编码为元数据过滤条件（不可被调用方覆盖）？ [Completeness, Spec §FR-011]
- [X] CHK005 - SC-004（零跨用户泄漏）的验证方法是否可操作？规范是否说明了验证需覆盖 InMemoryMemoryService 和 ChromaMemoryService 两种实现？ [Measurability, Spec §SC-004]
- [X] CHK006 - 规范是否明确禁止将 `session_id`（即 `run_id`）作为任何形式的访问凭证或隐含的用户标识？ [Security, Spec §FR-011, Gap]

---

## 接口契约与集成（Interface Contract & Integration）

- [X] CHK007 - `BaseMemoryService.add_session()` 的前置条件是否完整？`messages` 为空列表时的行为（静默跳过 vs 报错）是否在规范中明确？ [Clarity, Spec §FR-007, contracts/memory_service.py]
- [X] CHK008 - `contracts/memory_service.py` 中定义的 `top_k ≤ 0` 返回 `[]` 行为，是否在 `spec.md §FR-007` 中有对应说明？两处描述是否一致？ [Consistency, contracts/memory_service.py, Spec §FR-007]
- [X] CHK009 - `RecallMemoryTool` 的 `user_id` 来源是否已指定？是工具实例化时注入，还是从 Agent 上下文动态获取？ [Clarity, Spec §FR-012, Gap] <!-- 已修复 I2：tasks.md T023 新增"user_id 在工具实例化时注入"说明 -->
- [X] CHK010 - 当 `memory_service=None` 时，`RecallMemoryTool` 的返回行为是否有明确规范（抛异常 vs 返回"无记忆服务"提示文本）？ [Edge Case, Spec §FR-012, Gap] <!-- 已修复 I3：FR-013 新增"返回结构化错误提示文本，不抛出异常" -->
- [X] CHK011 - `memory_service` 的注入方式是否明确为"仅构造时注入，不支持运行时替换"？这与 FR-014（DI 方式注入）的表述是否一致？ [Clarity, Spec §FR-014]
- [X] CHK012 - 跨两次 `run()` 的操作顺序是否有规范说明：第 N 次 `run()` 归档（archive）与第 N+1 次 `run()` 注入（inject）之间是否有时序保证？ [Consistency, Spec §FR-007, FR-010]
- [X] CHK013 - 调用方多次传入相同 `run_session_id` 跨不同 `run()` 调用时，`add_session` 是否会追加还是覆盖？规范是否定义了 session_id 唯一性约束？ [Clarity, Spec §FR-007, Gap] <!-- 已修复 I4：contracts/memory_service.py add_session 新增"session_id 不要求唯一；多次归档时追加而非覆盖" -->

---

## 异常降级与容错（Exception Degradation & Resilience）

- [X] CHK014 - 嵌入 API 失败的重试次数（1次）和退避时间（1s）是否在规范中明确？还是仅在 research.md Decision 8 中描述而未写入 spec.md？ [Completeness, Spec §Edge Cases, research.md §Decision 8] <!-- 已修复 I5：Edge Cases 明确"最多重试 1 次（退避 1s）" -->
- [X] CHK015 - `ContextSummarizer` 的冷却期时长（30s）是否在规范中有明确说明，或仅存在于 data-model.md？是否允许通过参数配置？ [Clarity, data-model.md §ContextSummarizer, Gap] <!-- 已修复 I6：data-model.md ContextSummarizer 新增 cooldown_seconds: int = 30 构造参数 -->
- [X] CHK016 - FR-007（异常处理子条款）的"返回空结果"是否明确了具体类型：`search()` 失败返回 `[]`，`add_session()` 失败静默跳过——这两种行为是否分别有规范？ [Clarity, Spec §FR-007]
- [X] CHK017 - 当 `strategy="summarize"` 且摘要 LLM 调用失败时，回退到 `sliding_window` 是一次性的还是会重置策略？下次截断时是否再次尝试摘要？ [Clarity, Spec §FR-004, Edge Cases] <!-- 已修复 I7：Edge Cases 新增冷却期行为说明：30s 冷却期内使用 sliding_window，冷却期后恢复摘要，策略不重置 -->
- [X] CHK018 - 当 `ChromaMemoryService` 的嵌入失败导致 `add_session` 静默跳过后，该 session 的消息是否永远丢失？规范是否明确接受这一数据损失？ [Coverage, Spec §Edge Cases, Gap] <!-- 已知风险，接受：hermes-agent 非致命异常模式；Edge Cases 中"返回空结果静默跳过"即明示接受数据丢失 -->
- [X] CHK019 - 规范是否定义了当记忆操作失败（warning 日志）时，用户（开发者）是否会收到任何通知，还是仅依赖 Callback 系统？ [Completeness, Spec §FR-015] <!-- 已修复 I13：FR-015 和 data-model.md 明确失败时通过 on_error(warning=True) 发出非致命事件 -->

---

## 数据生命周期与合规（Data Lifecycle & Compliance）

- [X] CHK020 - `delete(user_id, session_id=None)` 全删与 `delete(user_id, session_id=X)` 精删的行为是否都有明确规范？两种模式在 spec.md 中是否都有描述？ [Completeness, Spec §FR-007]
- [X] CHK021 - 当 `delete()` 传入的 `session_id` 不属于该 `user_id` 时，规范是否定义了行为（静默跳过 vs 抛异常 vs 返回计数）？ [Edge Case, Spec §FR-007, Gap] <!-- 已修复 I8：contracts/memory_service.py delete 新增"session_id 不属于该 user_id 时静默跳过" -->
- [X] CHK022 - `ChromaMemoryService` 的 `delete()` 是否有明确的实现要求，还是默认继承 `NotImplementedError`（违反 GDPR 合规意图）？ [Completeness, Spec §FR-007] <!-- 已修复 I9/I14：Assumptions、contracts、tasks 明确 Phase 3 内置 InMemory 与 Chroma 均必须实现 delete() -->
- [X] CHK023 - 规范是否定义了记忆数据的保留期限（如"进程重启后 InMemory 数据丢失"是预期行为还是需要文档说明）？ [Coverage, Spec §Assumptions, Gap] <!-- 已知风险，接受：Phase 3 仅实现单进程内记忆服务（Assumptions 已明确），进程重启数据丢失为预期设计 -->
- [X] CHK024 - `delete()` 操作失败时的行为是否与 FR-007（异常处理子条款）的降级模式一致（warning + 静默跳过）？规范是否对此有明确描述？ [Consistency, Spec §FR-007]

---

## 异步与会话隔离（Async & Session Isolation）

- [X] CHK025 - 规范是否明确 `ConversationMemory` 是 per-`run()` 实例？同一 `ReactAgent` 对象连续调用两次 `run()` 时，历史记忆是否重置？ [Clarity, Spec §Key Entities] <!-- 已修复 I15：spec/data-model 明确 ConversationMemory 为 Agent 实例级短期历史，长期归档只切片本次 run 新增消息 -->
- [X] CHK026 - `InMemoryMemoryService._store` 的并发安全需求是否已说明？规范是否定义了多个并发 `run()` 调用（不同用户）同时写入时的预期行为？ [Completeness, Constitution §XII, Gap] <!-- 已修复 I10：FR-008 新增 asyncio.Lock 并发安全要求；tasks.md T015 新增并发安全测试 -->
- [X] CHK027 - `TokenCounter` 被明确规范为同步（CPU-only，无 I/O）是否与宪法 VIII（Phase 3+ I/O-bound 组件 MUST 为 async）不矛盾？同步设计的理由是否在规范中有说明？ [Consistency, Constitution §VIII, data-model.md §TokenCounter] <!-- 已知风险，接受：宪法 VIII 针对 I/O-bound 操作；TokenCounter 为 CPU-only 无 I/O（tiktoken 纯 CPU 编码），同步设计合理，无矛盾 -->

---

## 非功能需求质量（Non-Functional Requirement Quality）

- [X] CHK028 - SC-005（≤100ms 延迟）的测量起点和终点是否明确定义？是 `search()` 方法内部耗时还是包含网络往返？ [Measurability, Spec §SC-005]
- [X] CHK029 - SC-002（≤5% token 计量误差）的参考基准是否定义？是与 OpenAI API 实际 token 消耗对比，还是与 tiktoken 精确计数对比？ [Measurability, Spec §SC-002] <!-- 已修复 I11：SC-002 新增"通过集成测试对比 tiktoken 计数与 OpenAI API 实际 usage.total_tokens 验证" -->
- [X] CHK030 - SC-001（20+ 轮对话 100% 成功率）的测试场景是否足够具体？工具调用频率、中英文比例、工具输出大小是否有说明？ [Clarity, Spec §SC-001] <!-- 已修复 I12：SC-001 新增"测试场景定义：至少 5 次工具调用，中英文混合，单次工具输出 ≤2000 tokens" -->
- [X] CHK031 - 当 `max_tokens` 截断触发后保留的消息数量与 `keep_last_n` 设定不一致时，规范是否说明了以哪个为准（token 阈值优先还是消息数优先）？两个阈值的交互逻辑是否完整定义？ [Clarity, Spec §FR-002] <!-- 已修复 I16：Edge Cases/data-model/tasks 明确保留保护区优先；保护区自身超限时允许暂时超限并发 warning -->

---

## Notes

- 通过标准：全部 31 项 `[X]` 后方可执行 `/speckit-implement`
- 标记为 `[Gap]` 的项若评估后确认"当前阶段不需要"，可改为 `[X]` 并在行尾注明 `<!-- 已知风险，接受 -->`
- 发现问题时在 [spec.md](../spec.md) 或 [tasks.md](../tasks.md) 中直接修复，再回来勾选

## 门控结论

**状态**: ✅ 全部通过（31/31）  
**完成时间**: 2026-05-12  
**修复摘要**:
- 16 项经规范修订后通过（I1–I16，涉及 spec.md / contracts / data-model.md / tasks.md）
- 3 项已知风险接受（CHK018/023/027）
- 15 项直接通过

**下一步**: 执行 `/speckit-implement` 开始 Phase 3 代码实现
