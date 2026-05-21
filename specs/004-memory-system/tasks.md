---
description: "Task list for Phase 3 — Agent Memory System"
---

# Tasks: Agent Memory System（Phase 3）

**Input**: `specs/004-memory-system/`  
**Prerequisites**: plan.md ✓、spec.md ✓、research.md ✓、data-model.md ✓、contracts/ ✓  
**Branch**: `004-memory-system` | **Date**: 2026-05-12

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件，无依赖）
- **[Story]**: 所属 User Story（US1 / US2 / US3）
- 每个任务对应一次独立 commit

---

## Phase 1: Setup（共享基础设施）

**目标**：新增 optional 依赖声明 + 创建新包目录结构

- [ ] T001 在 pyproject.toml 中新增 `[memory]` optional extra（tiktoken>=0.5.0）和 `[chroma]` optional extra（chromadb>=0.4.0）
- [ ] T002 [P] 创建新包目录及空 `__init__.py`：`myreactagent/memory/compression/`、`myreactagent/memory/service/`、`myreactagent/schemas/`（若不存在）

**Checkpoint**: 依赖声明和目录结构就绪，后续所有 import 路径合法

---

## Phase 2: Foundational（阻塞性前置任务）

**目标**：TokenCounter、MemoryEntry 模型、Callback 钩子——三个模块被 US1/US2/US3 共同依赖，必须先于所有 User Story 完成

⚠️ **CRITICAL**: 此 Phase 未完成，任何 User Story 不得开始实现

- [ ] T003 实现 `TokenCounter`（tiktoken 封装 + 降级估算 + 1次初始化 warning）in `myreactagent/memory/token_counter.py`
- [ ] T004 为 `TokenCounter` 编写单元测试（中英文计量、工具调用 overhead、tiktoken 未安装降级路径）in `tests/unit/test_token_counter.py`（依赖 T003 接口定义稳定）
- [ ] T004b 为 `TokenCounter` 编写集成精度测试（对比 OpenAI API `usage.total_tokens`，误差 ≤ 5%，标记 `@pytest.mark.integration`）in `tests/integration/test_token_counter_accuracy.py`（依赖 T003，需 `RUN_INTEGRATION_TESTS=1`）
- [ ] T005 [P] 创建 `MemoryEntry` Pydantic v2 模型（含 user_id/session_id 非空校验）in `myreactagent/schemas/memory.py`
- [ ] T006 [P] 在 `myreactagent/callbacks/base.py` 新增三个 memory 钩子（`on_memory_search_start`、`on_memory_search_end`、`on_memory_add`，默认空实现）

**Checkpoint**: Foundation 就绪——`TokenCounter`、`MemoryEntry`、Callback 钩子均可独立 import 和测试

---

## Phase 3: User Story 1 — 上下文窗口智能管理（Priority: P1）🎯 MVP

**Goal**: 用 tiktoken 精确 token 计量替换字符数估算，实现 token-aware 截断（DI-001 工具输出 + DI-002 上下文窗口），支持可选 LLM 摘要压缩

**Independent Test**:
```bash
.venv/bin/python -m pytest tests/unit/test_token_counter.py tests/unit/test_memory.py -v
# 预期：token 截断不超限，工具输出截断正确，tool_call+result 原子对受保护
```

### US1 实现任务

- [ ] T007 [P] [US1] 在 `myreactagent/tools/base.py` 中为 `BaseTool` 新增 `max_output_tokens: int | None = None` 字段
- [ ] T008 [US1] 在 `myreactagent/tools/registry.py` 实现 DI-001：`execute()` 返回前对工具输出做 token-aware 截断（含截断提示文本）（依赖 T003、T007）
- [ ] T009 [US1] 升级 `myreactagent/memory/conversation.py`：新增 `max_tokens`、`token_counter`、`strategy`、`summarizer` 参数签名，`_truncate()` 在 `strategy="sliding_window"` 分支下同时检查消息数和 token 数（DI-002）；**仅实现 sliding_window 分支**，不实现 strategy 判断逻辑；含初始化时 `max_tokens` 不为 None 且小于系统提示 token 数时抛出 `ConfigurationError` 的参数校验（依赖 T003）
- [ ] T010 [US1] 实现 `ContextSummarizer`（LLM 增量摘要、冷却期机制、失败返回 None）in `myreactagent/memory/compression/summarizer.py`
- [ ] T011 [US1] 在 `myreactagent/memory/conversation.py` 追加 `strategy="summarize"` 分支逻辑（在 T009 合并后进行）：调用 `ContextSummarizer`，失败时自动回退滑动窗口截断（依赖 T009、T010）
- [ ] T012 [US1] 在 `tests/unit/test_memory.py` 新增 token-aware 截断测试（token 不超限、原子对保护 token 边界、summarize 模式回退、保护区自身超出 `max_tokens` 时 warning、`max_tokens` < system_prompt tokens 时抛出 `ConfigurationError`）

**Checkpoint**: US1 功能完整——精确 token 截断 + 摘要压缩可独立验证，Phase 2 全部测试零回归

---

## Phase 4: User Story 2 — 跨会话长期记忆（Priority: P2）

**Goal**: `BaseMemoryService` ABC + `InMemoryMemoryService` 默认实现 + ReactAgent pre-loop 注入 + auto_archive，用户数据完全隔离；`ChromaMemoryService` 作为可选内置 ChromaDB 适配器验证长期记忆后端可替换，不绑定框架核心

**Independent Test**:
```bash
# 单元测试（零外部依赖）
.venv/bin/python -m pytest tests/unit/test_memory_service.py tests/unit/test_react_agent_memory.py -v
# 预期：多用户隔离零泄漏，run() 前注入，run() 后自动归档，memory_service=None 时零回归

# 集成测试（需 RUN_INTEGRATION_TESTS=1 + API Key）
RUN_INTEGRATION_TESTS=1 .venv/bin/python -m pytest tests/integration/test_chroma_service.py -v
```

### US2 实现任务

- [ ] T013 [US2] 实现 `BaseMemoryService` ABC（`add_session`、`search`、`delete` 抽象方法）in `myreactagent/memory/service/base.py`（依赖 T005）
- [ ] T014 [US2] 实现 `InMemoryMemoryService`（dict 存储 + 关键词匹配 + 用户隔离 + hermes-agent 非致命异常模式）in `myreactagent/memory/service/in_memory.py`（依赖 T013）
- [ ] T015 [US2] 为 `InMemoryMemoryService` 编写单元测试（add/search/delete、多用户隔离、空库场景、top_k=0 边界、asyncio.Lock 并发安全：多个并发 `add_session` 不产生竞态）in `tests/unit/test_memory_service.py`
- [ ] T016 [US2] 在 `myreactagent/agent/react.py` 新增 `memory_service`、`auto_archive`、`user_id` 构造参数，并为 `run()`、`arun()`、`run_stream()`、`arun_stream()` 新增可选 `run_session_id: str | None = None` 参数（None 时自动复用当次 `run_id`）（向后兼容，依赖 T006、T013）
- [ ] T017 [US2] 实现 `ReactAgent._inject_long_term_memories()`：pre-loop 检索 Top-K 记忆并生成 `<memory>` XML 块，**临时修改系统提示字符串（非持久化，不写入 ConversationMemory，每次 run() 重新构建）**；注入后若总 token 仍超 `max_tokens`，`<memory>` 块享有保护区优先级，对普通历史消息执行额外截断（依赖 T016）
- [ ] T018 [US2] 实现 `ReactAgent._archive_session()`：post-loop `auto_archive=True` 时调用 `memory_service.add_session(session_id=run_id, user_id=self.user_id, messages=new_messages)`（**只归档本次 run 新增消息，memory 归档 session_id 字段传入当次 run_id 或显式 run_session_id 值**，依赖 T016）
- [ ] T019 [US2] 为 ReactAgent + MemoryService 集成编写测试（注入时机、auto_archive 开关、只归档本次 run 新增消息、memory_service=None 零回归、MemoryService 抛异常时 `on_error(warning=True)` 事件触发验证、记忆注入后仍超 max_tokens 时 `<memory>` 块保留而普通历史被截断）in `tests/unit/test_react_agent_memory.py`
- [ ] T020 [P] [US2] 在 `myreactagent/llm/client.py` 新增 `async embed(text: str) -> list[float]` 方法（向量型 MemoryService 适配器所需，ChromaMemoryService 首先使用）
- [ ] T021 [US2] 实现 `ChromaMemoryService`（可选内置 ChromaDB 适配器；in-process chromadb + `LLMClient.embed()` + `user_id` 元数据强制过滤 + 嵌入失败降级 + delete 用户范围删除）in `myreactagent/memory/service/chroma.py`（依赖 T013、T020）
- [ ] T022 [US2] 为 `ChromaMemoryService` 编写集成测试（向量检索、嵌入 API 失败 warning+降级、delete 按 user_id/session_id 删除）in `tests/integration/test_chroma_service.py`（标记 `@pytest.mark.integration`）

**Checkpoint**: **US2 核心验收（T013-T019）完成即视为 US2 功能完整**；T021-T022（ChromaMemoryService）为可选增强，非门控路径

---

## Phase 5: User Story 3 — Agent 主动记忆召回（Priority: P3）

**Goal**: `RecallMemoryTool` 让 Agent 在推理循环中按需主动查询历史，作为标准 `BaseTool` 可挂载任意 Agent

**Independent Test**:
```python
# Agent 自主调用 recall_memory 工具，结果纳入推理链
agent = ReactAgent(tools=[recall_tool], memory_service=memory_service, user_id="alice")
result = await agent.arun("上次那个 API 配置还有效吗？")
# → Agent 调用 recall_memory("API 配置") → 获取记忆 → 基于记忆回答
```

### US3 实现任务

- [ ] T023 [US3] 实现 `RecallMemoryTool(BaseTool)`（`query: str` 参数，调用 `memory_service.search()`，返回格式化记忆文本；**`user_id` 在工具实例化时注入，与 `memory_service` 同级构造参数**）in `myreactagent/tools/memory.py`（依赖 T013）
- [ ] T023b [US3] 为 `RecallMemoryTool` 编写单元测试（正常搜索返回格式化文本、空结果时返回提示文本、user_id 从 Agent 透传验证、memory_service=None 时返回错误提示而非崩溃）in `tests/unit/test_tools_memory.py`（依赖 T023）

**Checkpoint**: US3 功能完整——`RecallMemoryTool` 可作为独立工具挂载，Agent 可自主触发记忆查询

---

## Final Phase: Polish & 完成门控

**目标**：导出符号更新、Phase 3 完成门控示例、全量测试验收

- [ ] T024 [P] 更新 `myreactagent/memory/__init__.py`：导出 `TokenCounter`、`ConversationMemory`、`ContextSummarizer`
- [ ] T025 [P] 更新 `myreactagent/memory/service/__init__.py`：导出 `BaseMemoryService`、`InMemoryMemoryService`（`ChromaMemoryService` 懒加载，未安装 chromadb 时给出安装提示；文档说明开发者可实现自定义 `BaseMemoryService`）
- [ ] T026 创建 Phase 3 完成门控示例 `examples/02_memory_agent.py`（两次 `run()` 之间记忆连贯性演示，含 Callback 监控输出）

**最终验收**:
```bash
# 全量单元测试（无需 API Key）
.venv/bin/python -m pytest tests -v -m "not integration"
# 预期：全绿，无回归

# Phase 3 完成门控
.venv/bin/python examples/02_memory_agent.py
# 预期输出：
# [Run 1] Agent 记录代码风格偏好...
# [Run 2] Agent 引用记忆，按 Google Python Style Guide 风格输出
```

---

## 依赖图与执行顺序

### Phase 依赖关系

```
Phase 1 (Setup)
    ↓
Phase 2 (Foundational: TokenCounter T003, MemoryEntry T005, Callbacks T006)
    ↓ BLOCKS ALL USER STORIES
    ├── Phase 3 (US1: T007→T012)     ← 依赖 T003
    ├── Phase 4 (US2: T013→T022)     ← 依赖 T003, T005, T006
    └── Phase 5 (US3: T023)          ← 依赖 T013（BaseMemoryService）
            ↓ ALL COMPLETE
        Final Phase (T024→T026)
```

### User Story 内部依赖

**US1 (Phase 3)**:
- T007（工具字段）可与 T009（ConversationMemory）并行
- T008 依赖 T003 + T007
- T010（ContextSummarizer）独立，可与 T009 并行
- T011 依赖 T009 + T010
- T012（测试）依赖 T008 + T011

**US2 (Phase 4)**:
- T013（BaseMemoryService）→ T014（InMemory）→ T015（测试）
- T016（ReactAgent 参数）→ T017（注入）→ T018（归档）→ T019（测试）
- T020（LLMClient.embed）→ T021（Chroma）→ T022（集成测试）
- T013 + T020 可与 US1 Phase 3 并行开发（不同文件）

**US3 (Phase 5)**:
- T023 依赖 T013，但与 US2 剩余任务（T016-T022）可并行

### 并行机会

**Phase 2 内部**:
```
T003 (TokenCounter 实现)
T004 (TokenCounter 单元测试) ← 依赖 T003 接口定义，通常在同一 PR 内完成
T004b (TokenCounter 集成精度测试) ← 依赖 T003，可在单元测试后补充
T005 (MemoryEntry 模型)   ← 与 T003 完全独立
T006 (Callback 钩子)       ← 与 T003/T005 完全独立
```

**Phase 3 内部**:
```
T007 (tools/base.py)          ← 与 T009 无依赖
T009 (ConversationMemory 升级) ← 与 T007 无依赖
T010 (ContextSummarizer)       ← 与 T007/T009 无依赖
```

**跨 Phase**:
```
US1 Phase 3 (T007-T012)   ← 可与 US2 Phase 4 T013/T020 并行（不同文件）
T021 (ChromaMemoryService) ← 可与 T016-T019 (ReactAgent 集成) 并行
```

---

## 实现策略

### MVP 优先（仅 US1）

1. 完成 Phase 1 Setup
2. 完成 Phase 2 Foundational（仅需 T003、T004）
3. 完成 Phase 3 US1（T007-T012）
4. **停止验证**：`.venv/bin/python -m pytest tests/unit/test_token_counter.py tests/unit/test_memory.py -v`
5. token-aware 截断功能可独立交付

### 增量交付

1. Setup + Foundational → T001-T006
2. US1（精确截断 + 摘要）→ T007-T012 → 验证
3. US2（长期记忆 + ReactAgent 集成）→ T013-T022 → 验证
4. US3（主动召回工具）→ T023 → 验证
5. Polish + 完成门控 → T024-T026

---

## 备注

- `[P]` 任务操作不同文件，无前序依赖，可并行执行
- `[USn]` 标签追溯任务到对应 User Story，支持独立交付验证
- ChromaMemoryService（T021-T022）为可选内置适配器，US2 核心验收不依赖它；长期记忆核心只依赖 `BaseMemoryService`
- `tests/integration/test_chroma_service.py` 和 `tests/integration/test_token_counter_accuracy.py` 标记 `@pytest.mark.integration`，默认不执行
- 每个任务完成后在此文件将 `[ ]` 改为 `[X]` 标记已完成
