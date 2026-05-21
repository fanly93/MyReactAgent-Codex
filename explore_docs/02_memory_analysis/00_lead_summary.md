# Agent Memory 系统横向研究：Lead 总汇报告

> **研究范围**：6 个主流开源 Agent 框架的 Memory 实现深度分析  
> **分析日期**：2026-05-12  
> **目标**：为 MyReactAgent Phase 3（长短期记忆）提供设计决策依据  
> **子报告清单**：
> - `01_competitive_analysis_memory.md` — 已有竞争分析文档汇总
> - `02_langchain_memory.md` — LangChain Memory 源码深挖
> - `03_langgraph_memory.md` — LangGraph Checkpoint/Store 源码深挖
> - `04_deepagents_memory.md` — DeepAgents MemoryMiddleware 源码深挖
> - `05_adk_memory.md` — Google ADK-Python Memory 源码深挖
> - `06_agentscope_memory.md` — AgentScope Memory 源码深挖
> - `07_hermes_memory.md` — hermes-agent Memory 源码深挖
> - `08_openai_agents_memory.md` — OpenAI Agents SDK Memory 源码深挖
> - `09_langchain_family_comparison.md` — LangChain 家族横向对比

---

## 一、研究背景与方法论

本次研究对 `reference_projects/` 下 6 个开源 Agent 框架（LangChain、LangGraph、DeepAgents、Google ADK-Python、AgentScope、hermes-agent）以及 OpenAI Agents SDK 的 Memory 实现进行了系统性源码级深挖，并参照了 `explore_docs/01_competitive_analysis/` 中已有的竞争分析文档。

**研究方法**：
- 源码级分析（grep 关键词 + 阅读完整实现文件）
- 接口设计提取（ABC 抽象类、方法签名、数据模型）
- 模式归纳（跨框架共性与差异识别）
- Phase 3 落地建议生成

---

## 二、核心发现：六大 Memory 实现模式

通过对所有框架的分析，归纳出 6 种主流 Memory 实现模式：

### 模式 A：外挂式历史管理（LangChain Memory，已弃用）

**代表**：LangChain `ConversationBufferMemory`、`ConversationSummaryMemory`  
**机制**：在 Chain 旁挂一个 `BaseMemory` 对象，调用前 `load_memory_variables()`，调用后 `save_context()`  
**问题**：无法感知工具调用消息；v0.3.1 起标记为弃用，v2.0.0 计划移除  
**教训**：Memory 不能是 Agent 的附属品，必须是执行流程的一等公民

### 模式 B：状态即记忆（LangGraph Checkpoint）

**代表**：LangGraph `InMemorySaver`、`SqliteSaver`、`PostgresSaver`  
**机制**：图的 State 本身就是记忆；每步自动 Checkpoint；`thread_id` 实现多用户隔离  
**核心结构**：
```python
class State(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]  # Reducer 模式

checkpoint = {
    "id": "uuid6",         # 单调递增，可排序
    "channel_values": ..., # 完整状态
    "channel_versions": ..., # 版本号，驱动节点重执行决策
    "versions_seen": ...,  # 每个节点已处理的版本
}
```
**优势**：自动持久化、时间旅行、完整版本历史、框架级多用户隔离

### 模式 C：插件式向量记忆（hermes-agent MemoryProvider）

**代表**：hermes-agent `MemoryProvider` ABC + `MemoryManager`  
**机制**：双轨制——循环前 `prefetch_all()`（Top-3 向量检索）+ 工具级主动召回  
**核心接口**：
```python
class MemoryProvider(ABC):
    def prefetch_all(self, user_message: str) -> str | None: ...  # 预取相关记忆
    def sync_all(self) -> None: ...                              # 循环后回写
```
**上下文压缩**：`context_compressor.py` 实现 PreFlight Token 检查（字符数//4 估算），超阈值触发 LLM 摘要（最多3轮），保留 system prompt + 首尾消息

### 模式 D：分层服务式记忆（Google ADK MemoryService）

**代表**：ADK `BaseMemoryService` + `BaseSessionService`  
**机制**：Session（短期）和 MemoryService（长期）双层架构；State Delta 机制跟踪状态变化  
**核心接口**：
```python
class BaseMemoryService(ABC):
    async def add_session_to_memory(self, session: Session) -> None: ...
    async def search_memory(self, *, app_name, user_id, query) -> SearchMemoryResponse: ...

class State:  # app/user/session/temp 四级作用域
    APP_PREFIX = "app:"    # 跨用户共享
    USER_PREFIX = "user:"  # 跨会话共享
    TEMP_PREFIX = "temp:"  # 不持久化
```
**向量后端**：`VertexAiRagMemoryService` 上传事件 JSON，RAG 向量检索；`source_display_name` 编码多用户隔离

### 模式 E：多后端标注式记忆（AgentScope MemoryBase）

**代表**：AgentScope `InMemoryMemory`、`RedisMemory`、`AsyncSQLAlchemyMemory`、`TablestoreMemory`  
**机制**：Mark 系统对消息语义标注；自动 Token 压缩内置于 ReActAgent；Long-term Memory 插件化  
**核心数据结构**：
```python
# 消息+标记的元组列表
content: list[tuple[Msg, list[str]]] = []

# Mark 操作
await memory.add(msg, marks="hint")
await memory.get_memory(exclude_mark="compressed")
await memory.delete_by_mark("hint")
```
**独特亮点**：唯一框架内置 Redis/SQL/云存储多后端 Working Memory；Mark 系统兼顾灵活性与可控性

### 模式 F：文件化知识记忆（DeepAgents MemoryMiddleware）

**代表**：DeepAgents `MemoryMiddleware` + AGENTS.md  
**机制**：Memory 以 Markdown 文件存储；Agent 通过 `edit_file` 工具主动写入；启动时全量加载注入系统提示  
**存储层**：
- `StateBackend`：线程内临时（存 LangGraph files 通道）
- `StoreBackend`：跨线程持久（基于 `BaseStore` 命名空间）
**独特亮点**：`PrivateStateAttr` 不序列化到 Checkpoint；支持 Anthropic Prompt Caching 的 ephemeral 标记

---

## 三、OpenAI Agents SDK：服务端委托模式

OpenAI Agents SDK 采用截然不同的路线——**服务端委托优先**：

| 层次 | 机制 | 范围 |
|------|------|------|
| 第一层 | `generated_items` RunItem 列表 | 单次 `Runner.run()` 内 |
| 第二层 | `Session` 协议（SQLite / Conversations API） | 跨次调用持久化 |
| 第三层 | `conversation_id` / `previous_response_id` | OpenAI 服务端全托管 |

**13种 RunItem 类型**（`MessageOutputItem`、`ToolCallItem`、`HandoffCallItem`、`CompactionItem` 等）提供强类型历史管理；`run_items_to_input_items()` 负责历史→API 格式转换；`ToolApprovalItem` 永不转换为模型输入（设计安全边界）。

**框架不内置长期记忆**——有意为之的设计决策，专注 Agent 编排，记忆扩展留给用户。

---

## 四、各维度横向对比

### 4.1 短期记忆管理

| 框架 | 实现方式 | Token 截断 | 压缩策略 | 多会话隔离 |
|------|---------|-----------|---------|-----------|
| LangChain | `BaseChatMessageHistory` + Buffer | `tiktoken` | LLM 摘要 | 应用层手动 |
| LangGraph | `Annotated[list, add_messages]` Reducer | 无内置 | 无内置 | `thread_id`（框架级） |
| DeepAgents | LangGraph messages 通道 | 依赖 LangGraph | 无内置 | `thread_id`（继承） |
| ADK | `Session.events: list[Event]` | `sliding_window` | LLM compaction | `app_name + user_id` |
| AgentScope | `list[tuple[Msg, list[str]]]` + Mark | Token 计数 | LLM 摘要（自动触发） | `user_id + session_id` |
| hermes-agent | 消息列表 + PreFlight 检查 | `字符数//4` | LLM 摘要（最多3轮） | 应用层 |
| OpenAI Agents | `list[RunItem]` 强类型 | 服务端 | `CompactionItem`（服务端） | `Session`（SQLite/服务端） |

### 4.2 长期记忆支持

| 框架 | 内置长期记忆 | 实现方式 | 检索机制 | 向量支持 |
|------|-----------|---------|---------|---------|
| LangChain | ✅ | `VectorStoreRetrieverMemory` | 向量相似度 | ✅（可插拔） |
| LangGraph | ✅（Store API） | `BaseStore` + `InMemoryStore` | 关键词+向量（可选） | ✅（可选） |
| DeepAgents | ✅ | AGENTS.md + `StoreBackend` | 全量加载（无检索） | ❌ |
| ADK | ✅ | `BaseMemoryService` ABC | 关键词（InMemory）/ 向量（RAG） | ✅（VertexAI） |
| AgentScope | ✅ | `Mem0LongTermMemory` / `ReMeLongTermMemory` | 向量相似度 | ✅（多后端） |
| hermes-agent | ✅ | `MemoryProvider` ABC（插件式） | 向量相似度（Top-3） | ✅（可插拔） |
| OpenAI Agents | ❌ | 无内置，需自定义工具 | — | ❌ |

### 4.3 持久化方案

| 框架 | 内存 | SQLite | PostgreSQL | Redis | 向量DB | 云存储 |
|------|------|--------|-----------|-------|--------|-------|
| LangChain | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| LangGraph | ✅ | ✅ | ✅ | — | ✅（Store） | — |
| DeepAgents | ✅（State） | — | — | — | — | ✅（Store） |
| ADK | ✅ | — | — | — | ✅（VertexAI） | ✅（Firestore） |
| AgentScope | ✅ | ✅（SQLAlchemy） | ✅（SQLAlchemy） | ✅ | ✅（Tablestore） | ✅（阿里云） |
| hermes-agent | ✅ | — | — | — | ✅（插件式） | — |
| OpenAI Agents | ✅ | ✅ | — | — | — | ✅（OpenAI服务端） |

### 4.4 记忆注入时机

| 注入模式 | 代表框架 | 触发时机 | 优点 | 缺点 |
|---------|---------|---------|------|------|
| 循环前预取 | hermes-agent、ADK PreloadMemoryTool | 每次 Agent 执行前 | 自动、无感 | 固定策略，不灵活 |
| 工具主动召回 | hermes-agent、ADK LoadMemoryTool、OpenAI | Agent 认为需要时 | 按需精准 | 依赖模型判断质量 |
| 状态自然流转 | LangGraph | 无需注入，历史即上下文 | 零额外开销 | 无语义检索能力 |
| 系统提示全量注入 | DeepAgents | Agent 启动时一次性 | 简单可靠 | 无检索，Token 成本高 |
| Prompt 变量槽 | LangChain（已弃用） | Chain 调用前 | 配置灵活 | 无法感知工具调用 |

---

## 五、关键设计决策分析

### 5.1 接口抽象层次

**最佳实践**：ADK 的 `BaseMemoryService` + hermes-agent 的 `MemoryProvider` ABC 代表了最清晰的接口设计：
- 短接口（仅 2-3 个方法：`add`/`search`/`clear`）
- 异步优先
- 支持可插拔后端

**反模式**：LangChain 的 Memory 体系接口太多（12+ 实现类），且与 Chain 强耦合，导致难以复用。

### 5.2 多用户隔离

| 隔离方式 | 代表 | 评价 |
|---------|------|------|
| `thread_id` 框架级 | LangGraph | ✅ 最干净，框架自动保证 |
| `app_name + user_id` | ADK | ✅ 多租户友好，双维度隔离 |
| `user_id + session_id` | AgentScope | ✅ 与 LangGraph 等效但更显式 |
| 应用层手动 | LangChain、hermes-agent | ⚠️ 依赖开发者自律，有泄漏风险 |

### 5.3 Token 管理策略

| 策略 | 实现方式 | 精度 | 开销 |
|------|---------|------|------|
| `tiktoken` 精确计数 | LangChain `ConversationTokenBufferMemory` | 高 | 中 |
| `字符数//4` 估算 | hermes-agent | 低（中文误差大） | 低 |
| `sliding_window` 消息数 | ADK | 中（粗粒度） | 低 |
| `trigger_threshold` Token计数 | AgentScope | 高 | 中 |
| 无内置（委托服务端） | LangGraph、OpenAI Agents、DeepAgents | — | — |

### 5.4 压缩摘要策略

最成熟的实现见于 hermes-agent（`context_compressor.py`）：
1. **保护区**：System Prompt + 首 N 条 + 尾 N 条 + 所有 tool_call/result 对不被压缩
2. **压缩区**：中间对话调用 LLM 生成摘要
3. **多轮压缩**：单次压缩后如仍超阈值，最多再压缩 2 轮
4. **失败回滚**：压缩失败保留原始消息，不静默丢失

---

## 六、LangChain 家族演进路径总结

（详见 `09_langchain_family_comparison.md`）

```
第一代 LangChain Memory（2022-2023）
  ├── 外挂式变量注入，Chain 的附属品
  ├── 12+ Memory 变体：Buffer、Summary、Token、Vector...
  └── 问题：无法感知工具调用 → v0.3.1 弃用

        ↓  范式转换

第二代 LangGraph Checkpoint（2023-2024）
  ├── State as Memory，图的一等公民
  ├── Checkpoint 自动持久化，thread_id 框架级隔离
  ├── Store API 补充跨线程全局知识库
  └── 优势：版本历史、时间旅行、分支执行

        ↓  能力延伸

第三代 DeepAgents MemoryMiddleware（2024-2025）
  ├── 知识文件化（AGENTS.md），Agent 自主管理
  ├── 知识与历史分离，结构化长期记忆
  ├── Prompt Caching 优化（ephemeral cache_control）
  └── 局限：无检索，全量加载，无 Token 截断
```

---

## 七、对 MyReactAgent Phase 3 的设计建议

### 7.1 推荐架构：双层记忆 + 可插拔后端

```
┌──────────────────────────────────────────────┐
│  MyReactAgent Phase 3 Memory 架构             │
├──────────────────────────────────────────────┤
│  层1：短期记忆（Working Memory）              │
│  ├─ ConversationMemory（消息列表）            │
│  ├─ Token 计数 + 截断（tiktoken）            │
│  └─ LLM 摘要压缩（参考 hermes-agent）        │
│                                              │
│  层2：长期记忆（Long-term Memory）           │
│  ├─ BaseMemoryService（ABC，可插拔）         │
│  ├─ InMemoryMemoryService（默认实现）        │
│  └─ VectorMemoryService（向量检索，可选）    │
└──────────────────────────────────────────────┘
```

### 7.2 接口设计建议（参考 ADK + hermes-agent）

```python
class BaseMemoryService(ABC):
    """长期记忆服务抽象接口"""

    @abstractmethod
    async def add_session(self, session_id: str, user_id: str,
                          messages: list[Message]) -> None:
        """将本次会话消息归档到长期记忆"""

    @abstractmethod
    async def search(self, *, user_id: str, query: str,
                     top_k: int = 3) -> list[MemoryEntry]:
        """语义检索相关历史记忆"""

    async def delete(self, *, user_id: str,
                     session_id: str | None = None) -> None:
        """删除指定用户/会话的记忆（GDPR 合规）"""
```

### 7.3 关键设计决策

| 决策点 | 推荐方案 | 参考框架 |
|-------|---------|---------|
| **短期记忆隔离** | `session_id` 显式隔离，不依赖全局状态 | LangGraph `thread_id` |
| **多用户隔离** | `user_id + session_id` 双键 | ADK `app_name + user_id` |
| **Token 计数** | `tiktoken` 精确计数（Phase 3 替换字符估算） | LangChain `ConversationTokenBufferMemory` |
| **压缩保护区** | System Prompt + 首尾各 N 条 + 所有 tool_call 对 | hermes-agent `context_compressor.py` |
| **长期记忆注入** | Pre-loop Top-3 检索注入（被动）+ 工具主动召回（主动） | hermes-agent 双轨制 |
| **接口抽象** | `BaseMemoryService` ABC，InMemory 为默认实现 | ADK |
| **向量后端** | Phase 3 默认 `chromadb`，接口可插拔 | hermes-agent `MemoryProvider` |
| **元数据必需字段** | `user_id`、`session_id`、`timestamp` | ADK、AgentScope |

### 7.4 Phase 3 实现优先级

**P0（必须实现）**：
- `ConversationMemory` 短期记忆，支持 `session_id` 隔离
- `tiktoken` 精确 Token 计数，替换 Phase 1-2 的字符数估算（DI-002）
- 工具输出 Token-aware 截断（DI-001）
- `BaseMemoryService` + `InMemoryMemoryService` 接口层

**P1（重要，Phase 3 内完成）**：
- LLM 摘要压缩（参考 hermes-agent 保护区策略）
- `ChromadbMemoryService` 向量长期记忆
- Pre-loop 自动检索注入（Top-3）

**P2（后续版本）**：
- 工具级主动召回（`recall_memory` 工具）
- 多后端切换（SQLite、Redis）
- GDPR 合规删除接口

### 7.5 应避免的反模式

1. **不要让 Memory 依附于 Agent**：Memory 应作为独立模块注入，而非 Agent 的属性
2. **不要用字符数估算 Token**：中文场景误差 2-3 倍，Phase 3 必须引入 tiktoken
3. **不要全量加载历史给 LLM**：无论多长的历史都要经过截断/摘要处理
4. **不要忽视工具调用消息的保护**：截断时 tool_call + tool_result 必须成对保留
5. **不要跳过用户隔离**：向量检索必须强制 `user_id` 过滤，防止跨用户数据泄漏

---

## 八、结论

通过对 7 个框架的系统性源码分析，本次研究的核心结论是：

1. **没有一个框架完美解决了所有 Memory 问题**——每个框架都在某个维度有取舍
2. **短期记忆的共识已达成**：消息列表 + Token 截断 + 可选 LLM 摘要，是行业标准
3. **长期记忆仍是差异化竞争点**：向量检索精度、注入时机策略、后端可插拔性是关键维度
4. **框架级多用户隔离是必须的**：不能依赖应用层自律，`session_id` 必须内嵌到接口
5. **接口设计比实现更重要**：ADK 的 `BaseMemoryService` 和 hermes-agent 的 `MemoryProvider` 代表了最佳实践

**MyReactAgent Phase 3 的最优策略**：借鉴 ADK 的双层接口设计（Session 短期 + MemoryService 长期），结合 hermes-agent 的 Pre-loop + 工具双轨注入，采用 AgentScope 的 `user_id + session_id` 多用户隔离，以 `tiktoken` 替换字符估算，实现生产级、可插拔的记忆系统。

---

*本报告由 8 个 subagent 并行深挖 + lead 汇总生成。各框架详细分析见对应子报告。*
