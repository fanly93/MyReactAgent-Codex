# Implementation Plan: Agent Memory System（Phase 3）

**Branch**: `004-memory-system` | **Date**: 2026-05-12 | **Spec**: [spec.md](spec.md)

---

## Summary

Phase 3 实现 MyReactAgent 的双层记忆系统：

1. **短期记忆升级**（US1 P1）：以 `tiktoken` 精确 token 计量替换字符数估算，实现 token-aware 截断（DI-001 工具输出 + DI-002 上下文窗口），支持可选 LLM 摘要压缩策略（参照 hermes-agent 保护区设计）
2. **长期记忆**（US2 P2）：`BaseMemoryService` 可插拔抽象 + `InMemoryMemoryService`（默认零依赖实现）+ `ChromaMemoryService`（可选内置 ChromaDB 适配器），pre-loop 自动预取注入 + auto_archive 自动归档，`user_id + run_id` 双键隔离；框架核心不绑定任何具体向量数据库
3. **主动召回工具**（US3 P3）：`RecallMemoryTool` 让 Agent 在推理循环中按需查询历史

**Phase 3 完成标志**：`examples/02_memory_agent.py` 演示跨会话记忆召回成功。

---

## Technical Context

**Language/Version**: Python 3.11+（现有）  
**Primary Dependencies**:
- `tiktoken>=0.5.0`（新增，optional `[memory]` extra；核心包未安装时字符估算降级）
- `chromadb>=0.4.0`（新增，optional `[chroma]` extra；未安装时使用 InMemory 关键词检索）
- `pydantic` v2（现有）
- `asyncio`（现有，Phase 2 已全面异步化）
- `openai` SDK（现有）
- `litellm`（现有，optional `[litellm]` extra）

**Storage**: `BaseMemoryService` 可插拔存储抽象；默认内存 dict；ChromaDB in-process 仅作为可选内置适配器
**Testing**: `pytest` + `pytest-mock`（现有）；集成测试 gated behind `RUN_INTEGRATION_TESTS=1`  
**Target Platform**: Python 3.11+ 库（单进程，无分布式后端）  
**Performance Goals**: 记忆操作延迟 ≤ 100ms/轮（不含向量检索），token 计量误差 ≤ 5%  
**Constraints**: 单进程；Redis/PostgreSQL 等分布式后端为 Phase 4 目标；摘要压缩默认关闭  
**Project Type**: Python 库（framework）

---

## Constitution Check

*GATE: 全部通过后进入实现阶段*

- [X] **I. Readability** — Phase 3 代码面向"理解 Agent 记忆机制的学习者"，TokenCounter / MemoryService / ContextSummarizer 各自独立，命名自描述，无过度抽象
- [X] **II. Dependencies** — `tiktoken`：替换 200+ 行自定义分词代码，宪法 II 明确列为 Phase 3 目标；`chromadb`：仅作为可选内置适配器依赖；均为 optional extra，核心包不强制安装；`chromadb` 单独放入 `[chroma]` 以避免基础 memory 能力强制安装向量依赖
- [X] **III. Explicit** — MemoryService 通过构造参数显式注入；`auto_archive`、`user_id`、`max_tokens` 均为显式参数；`tiktoken` 不可用时 warning 不静默
- [X] **IV. Layer Boundaries** — `memory/` 层不导入 `agent/`；新增 `schemas/memory.py` 供所有层使用；`BaseMemoryService` 是长期记忆唯一稳定契约；`ChromaMemoryService` 不导入 `agent/` 且仅作为可选适配器；层次：`utils → tools → llm/memory → agent → server`
- [X] **V. Phase Gate** — Phase 2 已完成（`examples/03_streaming_agent.py` + `examples/04_multi_agent.py` 通过）；Phase 3 完成门控：`examples/02_memory_agent.py`
- [X] **VI. Observability** — 新增 `on_memory_search_start/end`、`on_memory_add` 通过现有 `_emit()` 机制发出；MemoryService 内部不散布 print()
- [X] **VII. Event Format** — Memory 事件复用统一 JSON envelope（`event/data/timestamp/session_id/run_id/span_id`）；Phase 1 Python 回调层命名体系（`on_memory_*`）与 Phase 4 SSE 语义层（`memory_read/memory_write`）映射关系已在宪法 VII 中定义
- [X] **VIII. Async Rules** — `BaseMemoryService` 所有方法为 async；ChromaDB I/O 异步封装；`TokenCounter` 为同步（CPU操作，无I/O）；`ContextSummarizer.summarize()` 为 async
- [X] **IX. Retry/Fallback** — MemoryService 内部异常处理（hermes-agent 非致命模式）；嵌入 API 失败 1次重试 + warning + 返回空；摘要压缩失败回退到滑动窗口；符合宪法 IX 降级要求
- [X] **X. Tests** — 每个新模块对应测试文件：`tests/unit/test_token_counter.py`、`tests/unit/test_memory_service.py`、`tests/unit/test_memory.py`（升级）、`tests/integration/test_chroma_service.py`
- [X] **XI. HITL** — 记忆操作均为读/写操作，非破坏性，`is_destructive=False`；N/A
- [X] **XII. Session Isolation** — `InMemoryMemoryService._store` 为实例变量，非 class-level；`ConversationMemory` 为 Agent 实例级短期历史且无全局状态；长期记忆按 `user_id` 与 run 级 `session_id` 隔离；所有 `BaseMemoryService` 实现都必须强制用户隔离，ChromaDB 适配器通过 `user_id` 元数据过滤隔离，零全局可变状态
- [X] **XIII. Context Management** — TokenCounter + `max_tokens` 参数实现精确截断；`summarize` 策略实现锚定迭代摘要；保护区规则（system + 工具对 + keep_last_n）保持不变；完整实现宪法 XIII
- [X] **XIV. Validation** — `MemoryEntry` 为 Pydantic BaseModel；`user_id`/`session_id` 非空校验；`BaseMemoryService.search()` 返回 `list[MemoryEntry]` 强类型
- [X] **XV. Security** — `search()` MUST 强制 `user_id` 过滤（FR-011）；所有存储适配器不得允许调用方绕过用户过滤；ChromaDB 适配器使用 `where={"user_id": user_id}` 硬编码过滤条件；禁止跨用户泄漏
- [X] **XVI. Ecosystem** — `BaseMemoryService` ABC 可插拔，开发者可自行接入任意向量数据库或非向量存储，符合 ToolLoader 插件化精神；`RecallMemoryTool` 实现为标准 `BaseTool`，可挂载任意 Agent

---

## Project Structure

### 文档（本 feature）

```text
specs/004-memory-system/
├── plan.md              # 本文件
├── research.md          # 技术决策（8 条决策，已完成）
├── data-model.md        # 实体定义与接口设计
├── contracts/
│   ├── memory_service.py   # BaseMemoryService 接口契约
│   └── token_counter.py    # TokenCounter 接口契约
├── quickstart.md        # 7 个集成场景示例
├── checklists/
│   └── requirements.md  # 规范质量清单（已通过）
└── tasks.md             # Phase 3 输出（/speckit-tasks 生成）
```

### 源代码变更

```text
myreactagent/
├── memory/
│   ├── __init__.py                  # MODIFIED: 导出新符号
│   ├── conversation.py              # MODIFIED: 新增 max_tokens, strategy, token_counter, summarizer
│   ├── token_counter.py             # NEW: TokenCounter (tiktoken 封装)
│   ├── compression/
│   │   ├── __init__.py              # NEW
│   │   └── summarizer.py            # NEW: ContextSummarizer (LLM 增量摘要)
│   └── service/
│       ├── __init__.py              # NEW
│       ├── base.py                  # NEW: BaseMemoryService ABC
│       ├── in_memory.py             # NEW: InMemoryMemoryService (关键词匹配)
│       └── chroma.py                # NEW: ChromaMemoryService (可选内置 ChromaDB 适配器)
│
├── schemas/
│   ├── memory.py                    # NEW: MemoryEntry Pydantic 模型
│   └── (现有文件不变)
│
├── tools/
│   ├── base.py                      # MODIFIED: 新增 max_output_tokens: int | None
│   ├── registry.py                  # MODIFIED: DI-001 token-aware 工具输出截断
│   └── memory.py                    # NEW: RecallMemoryTool (US3 P3)
│
├── callbacks/
│   └── base.py                      # MODIFIED: 新增 on_memory_search_start/end, on_memory_add
│
└── agent/
    └── react.py                     # MODIFIED: memory_service, auto_archive, user_id,
                                     #           _inject_long_term_memories(), _archive_session()

examples/
└── 02_memory_agent.py               # NEW: Phase 3 完成门控示例

tests/
├── unit/
│   ├── test_token_counter.py        # NEW
│   ├── test_memory.py               # MODIFIED: 新增 token-aware 测试用例
│   ├── test_memory_service.py       # NEW: InMemoryMemoryService 单元测试
│   ├── test_react_agent_memory.py   # NEW: ReactAgent + MemoryService 集成测试
│   └── test_tools_memory.py         # NEW: RecallMemoryTool 单元测试
└── integration/
    ├── test_token_counter_accuracy.py # NEW: TokenCounter 精度集成测试
    └── test_chroma_service.py         # NEW: ChromaMemoryService 集成测试
```

---

## 实现阶段

### Phase A：短期记忆升级（US1 P1，DI-001 + DI-002）

**目标**：精确 token 计量 + 工具输出截断，零回归

**任务**：
1. `myreactagent/memory/token_counter.py` — 实现 `TokenCounter`，tiktoken 封装，降级策略
2. `myreactagent/memory/conversation.py` — 升级 `ConversationMemory`：新增 `max_tokens` + `token_counter` 参数，`_truncate()` 同时检查消息数和 token 数
3. `myreactagent/tools/base.py` — 新增 `max_output_tokens: int | None = None`
4. `myreactagent/tools/registry.py` — DI-001：`execute()` 返回前做 token-aware 截断
5. `tests/unit/test_token_counter.py` — 单元测试（中英文、工具调用、降级路径）
6. `tests/unit/test_memory.py` — 新增 token 截断、原子对保护 token 边界测试
7. `tests/integration/test_token_counter_accuracy.py` — 集成精度测试（`RUN_INTEGRATION_TESTS=1`）

**验收**：`.venv/bin/python -m pytest tests/unit/test_token_counter.py tests/unit/test_memory.py -v` 全部通过；集成精度测试在 `RUN_INTEGRATION_TESTS=1` 时通过

---

### Phase B：摘要压缩（US1 可选功能，P1）

**目标**：实现 LLM 增量摘要策略，参照 hermes-agent 保护区设计

**任务**：
1. `myreactagent/memory/compression/summarizer.py` — 实现 `ContextSummarizer`，含冷却期和失败回退
2. `myreactagent/memory/conversation.py` — 集成 `strategy="summarize"` 分支，触发 `ContextSummarizer`
3. 更新 `tests/unit/test_memory.py` — 摘要模式、LLM 失败回退 mock 测试

**验收**：摘要模式下超长对话 token 不超限，LLM 失败时自动回退到滑动窗口

---

### Phase C：长期记忆接口层（US2 P2 核心）

**目标**：BaseMemoryService + InMemoryMemoryService + Callback 集成

**任务**：
1. `myreactagent/schemas/memory.py` — `MemoryEntry` Pydantic 模型
2. `myreactagent/memory/service/base.py` — `BaseMemoryService` ABC
3. `myreactagent/memory/service/in_memory.py` — `InMemoryMemoryService`（关键词检索）
4. `myreactagent/callbacks/base.py` — 新增 `on_memory_search_start/end`、`on_memory_add`
5. `tests/unit/test_memory_service.py` — InMemoryMemoryService 单元测试（CRUD、用户隔离、空库场景）

**验收**：多用户并发检索零泄漏测试通过

---

### Phase D：ReactAgent 集成（US2 P2）

**目标**：pre-loop 记忆注入 + auto_archive + session_id 管理

**任务**：
1. `myreactagent/agent/react.py` — 新增 `memory_service`、`auto_archive`、`user_id` 构造参数，并为 `run()`、`arun()`、`run_stream()`、`arun_stream()` 新增 `run_session_id`
2. 实现 `_inject_long_term_memories()`：pre-loop 检索 Top-K 并生成 `<memory>` 注入块
3. 实现 `_archive_session()`：post-loop 调用 `memory_service.add_session()`，只归档本次 run 新增消息
4. `_emit()` 集成：检索前后发出 `on_memory_search_start/end`，归档后发出 `on_memory_add`
5. `tests/unit/test_react_agent_memory.py` — 注入时机、auto_archive、memory_service=None 零回归测试

**验收**：
```python
# 零回归：不配置 memory_service 时，Phase 2 全部非集成测试通过
.venv/bin/python -m pytest tests -v -m "not integration"  # 全绿
```

---

### Phase E：ChromaDB 可选适配器（US2 增强）

**目标**：提供一个内置 ChromaDB 适配器示例，证明 `BaseMemoryService` 可替换；不作为长期记忆唯一或默认存储后端

**任务**：
1. `myreactagent/memory/service/chroma.py` — `ChromaMemoryService`：in-process chromadb + `LLMClient.embed()` + user_id 过滤，实现 `BaseMemoryService` 契约
2. `LLMClient` 新增 `async embed(text: str) -> list[float]` 方法（`myreactagent/llm/client.py`）
3. `tests/integration/test_chroma_service.py` — 集成测试（`RUN_INTEGRATION_TESTS=1`），含嵌入 API 失败降级和 delete 测试

**验收**：`RUN_INTEGRATION_TESTS=1 .venv/bin/python -m pytest tests/integration/test_chroma_service.py -v` 通过

---

### Phase F：完成门控示例（US2 验收）

**目标**：`examples/02_memory_agent.py` 展示跨会话记忆召回

**内容**：
- 两次独立 `run()` 调用之间的记忆连贯性演示
- 使用 `InMemoryMemoryService`（无需外部依赖即可运行）
- 可选切换到 `ChromaMemoryService`（内置 ChromaDB 适配器，展示可插拔语义检索）
- Callback 监控输出显示记忆操作耗时

---

### Phase G：主动召回工具（US3 P3）

**目标**：`RecallMemoryTool` 作为标准 BaseTool 实现

**任务**：
1. `myreactagent/tools/memory.py` — `RecallMemoryTool(BaseTool)`：参数为 `query: str`，调用 `memory_service.search()`

**验收**：Agent 自主调用 recall_memory 工具，结果纳入推理链

---

## 依赖更新

```toml
# pyproject.toml 变更
[project.optional-dependencies]
memory = [
    "tiktoken>=0.5.0",
]
chroma = [
    "chromadb>=0.4.0",
]
litellm = ["litellm>=1.0.0"]   # 现有，不变

# 核心包 [project.dependencies] 不新增任何依赖
```

---

## 关键设计决策摘要

| 决策点 | 方案 | 参考来源 |
|-------|------|---------|
| Token 计量 | `tiktoken`，`cl100k_base` 回退 | 宪法 XIII，LangChain TokenBuffer |
| 摘要压缩 | 锚定迭代摘要，冷却期 + 失败回退 | hermes-agent `context_compressor.py` |
| 记忆接口 | `BaseMemoryService` ABC（3方法） | Google ADK `BaseMemoryService` |
| 默认实现 | `InMemoryMemoryService`（关键词匹配） | 宪法 II 最小依赖原则 |
| 可选向量适配器 | `ChromaMemoryService`（optional `[chroma]`） | 作为内置示例实现 `BaseMemoryService`，不绑定框架核心 |
| 用户隔离 | `user_id` 强制元数据过滤 | ADK `app_name+user_id`，AgentScope |
| Session 粒度 | 每次 `run()` = 独立 Session（复用 `run_id`） | 宪法 VII `run_id` 语义 |
| 归档触发 | 默认自动（`auto_archive=True`），可关闭 | ADK + hermes-agent 无感知归档 |
| 嵌入失败 | MemoryService 内部捕获 + warning + 返回空 | hermes-agent 非致命异常模式 |
| 记忆注入格式 | `<memory>` XML 块追加到系统提示末尾 | hermes-agent + ADK PreloadMemoryTool |
| Callback 接入 | `on_memory_search_start/end`、`on_memory_add` | 宪法 VI + FR-015 |

---

## Complexity Tracking

*无宪法违规，无需填写。*
