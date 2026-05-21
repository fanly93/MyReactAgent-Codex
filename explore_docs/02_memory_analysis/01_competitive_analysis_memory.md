# 竞争分析已有文档 Memory 内容汇总

> **来源**：`explore_docs/01_competitive_analysis/` 及 `reference_projects/multi_agent_orchestration_analysis.md`  
> **分析范围**：从已有竞争分析文档中提取所有 Agent Memory 相关信息  
> **完成日期**：2026-05-12

---

## 一、概述：已有文档的 Memory 覆盖情况

| 文档 | Memory 相关内容覆盖度 | 主要内容 |
|------|---------------------|---------|
| `analysis_summary.md` | ★★★★☆ | 短期/长期记忆设计建议、Phase 3 路线图 |
| `teammate1_agent_design_philosophy.md` | ★★★★★ | 各框架记忆机制深度对比、注入时机分析 |
| `teammate2_reference_projects_analysis.md` | ★★★★☆ | hermes-agent/ADK 实现细节、代码路径 |
| `multimodal_input_analysis.md` | ★☆☆☆☆ | 几乎无 Memory 相关内容 |
| `multi_agent_orchestration_analysis.md` | ★★★☆☆ | 多 Agent 场景下上下文传递 |

**总体覆盖度：约 60%**。记录最详细的框架：LangGraph、hermes-agent、ADK。记录不足的框架：OpenAI Agents SDK（几乎未涉及内存系统）。

---

## 二、各框架 Memory 信息摘录

### 2.1 LangGraph

**核心实现（来自 teammate2）**：
- 位置：`libs/langgraph/langgraph/graph/message.py`
- 核心：通过 `Annotated[list[BaseMessage], add_messages]` 实现 Reducer 模式
- `add_messages` 函数实现消息追加的显式语义声明
- Checkpoint 系统（`libs/checkpoint/langgraph/checkpoint/base/__init__.py` L167-363）支持持久化
- Channel 版本控制用于 BSP 调度决策

**设计理念**：State as Memory（状态即记忆），无需独立的 Memory 对象。

### 2.2 OpenAI Agents SDK

**核心实现（来自 teammate2）**：
- 位置：`src/agents/items.py` 和 `src/agents/run_internal/items.py`
- 模式：`generated_items: list[RunItem]` 累积消息历史
- `run_items_to_input_items()` 负责历史与 API 格式互转
- **问题**：框架无内置 Token 计数，交由服务端（`conversation_id`）管理

**关键缺失**：无内置长期记忆，完全依赖服务端 conversation_id 或自定义工具。

### 2.3 hermes-agent

**核心实现（来自 teammate2）**：
- Token 估算：粗粒度 `字符数 // 4`
- **预飞行压缩策略**（`run_agent.py` L11005-11063）：循环前检查 Token，超阈值触发最多3轮压缩
- Context Compressor（`agent/context_compressor.py`）使用 LLM 摘要中间历史
- 位置：`agent/memory_manager.py`、`agent/memory_provider.py`

**双层记忆架构**：
```
第一层：MemoryProvider ABC（插件式，任意后端）
  - prefetch_all(user_message)：循环前预取
  - sync_all()：循环后回写
第二层：memory_tool（工具级），模型可主动调用
  - memory_remember
  - memory_search
  - memory_forget
```

### 2.4 Google ADK

**核心实现（来自 teammate1）**：
- 消息结构：`Event` 而非 `Message`（含 `content`、`invocation_id`、`author`、`actions`、`partial` 等）
- Window 管理：`sliding_window` 策略触发 `_run_compaction_for_sliding_window()`
- `BaseMemoryService` ABC：`add_session_to_memory` + `search_memory` 双接口
- Vertex AI RAG 后端支持语义搜索

**状态分级**（来自 teammate2）：
- `app:` 前缀 → 应用级状态（跨用户）
- `user:` 前缀 → 用户级状态（跨会话）
- 无前缀 → 会话级状态
- `temp:` 前缀 → 临时状态（不持久化）

### 2.5 LangChain

**核心实现（来自 teammate1）**：
- 位置：`libs/core/langchain_core/chat_history.py`
- `BaseChatMessageHistory` ABC，子类实现持久化
- `ConversationTokenBufferMemory` 用 `tiktoken` 实现 Token 截断
- 向量存储：`BaseVectorStore` ABC，支持 Chroma/FAISS/Pinecone
- **注意**：从 v0.3.1 起 Memory 系统标记为弃用，推荐使用 LangGraph Checkpoint

### 2.6 DeepAgents（来自 multi_agent_orchestration_analysis）

**核心实现**：
- MemoryMiddleware 通过 LangGraph BaseStore 接入长期记忆
- Memory 格式：AGENTS.md（Markdown 文件）
- 每轮对话前自动检索并注入 AgentState

---

## 三、短期记忆实现对比

| 框架 | 实现方式 | Token 截断 | 压缩策略 |
|------|---------|-----------|---------|
| LangGraph | `Annotated[list, add_messages]` Reducer | 无内置 | 无内置（需自定义） |
| OpenAI Agents | `generated_items: list[RunItem]` | 无（服务端） | 无 |
| hermes-agent | 消息列表 + 字符数估算 | `字符数//4` | LLM 摘要（最多3轮） |
| ADK | `Session.events: list[Event]` | `sliding_window` | LLM compaction |
| LangChain | `BaseChatMessageHistory` | `tiktoken` | `ConversationSummaryMemory` |
| DeepAgents | LangGraph State messages | 依赖 LangGraph | 无内置 |

---

## 四、长期记忆实现对比

| 框架 | 是否内置 | 实现方式 | 检索方式 |
|------|---------|---------|---------|
| LangGraph Store | ✅ | `BaseStore` / `InMemoryStore` | 关键词 + 向量（可选） |
| OpenAI Agents | ❌ | 无，需自定义工具 | — |
| hermes-agent | ✅ | `MemoryProvider` ABC（插件式） | 向量相似度（Top-3） |
| ADK | ✅ | `BaseMemoryService` ABC | 关键词（InMemory）/ 向量（RAG） |
| LangChain | ✅ | `VectorStoreRetrieverMemory` | 向量相似度 |
| DeepAgents | ✅ | AGENTS.md + LangGraph Store | 全量加载（无检索） |

---

## 五、记忆注入时机模式

**模式 1：循环前注入（Pre-loop Injection）**
- hermes-agent：`prefetch_all()` 返回 Top-3 最相关记忆
- ADK：`PreloadMemoryTool` 在请求发送前注入
- LangChain：在 Chain 的 `prep_inputs()` 中注入

**模式 2：动态召回（Dynamic Recall via Tool）**
- hermes-agent：`memory_remember` / `memory_search` / `memory_forget` 工具
- ADK：`LoadMemoryTool` 供 Agent 主动调用
- DeepAgents：Agent 通过 `edit_file` 工具主动更新 AGENTS.md

**模式 3：完整历史共享**
- LangGraph：同一 `thread_id` 内所有节点共享完整 messages 历史
- ADK Sequential/Parallel Agent：完全共享 Session

---

## 六、记忆元数据与隐私设计

**必需元数据字段**（来自 teammate1 第 548-549 行）：
```
- user_id：用户隔离
- session_id：会话隔离
- timestamp：时间戳
```

**隐私防护**：
- 向量检索时强制 `user_id` 过滤（ADK、hermes-agent）
- `PrivateStateAttr` 不序列化到检查点（DeepAgents）
- `temp:` 前缀状态不持久化（ADK）

---

## 七、信息空白识别

| 框架 | 缺失的 Memory 信息 |
|------|-----------------|
| OpenAI Agents SDK | 完全无长期记忆文档，conversation_id 机制未详述 |
| LangChain | 弃用后的新 Memory API 迁移路径不清晰 |
| 所有框架 | 向量检索精度评估（retrieval 质量如何定量评判） |
| hermes-agent | MemoryProvider 与异构后端集成的完整示例 |
| ADK | 多用户并发下向量检索性能指标 |
| DeepAgents | Memory 文件过大时的截断/摘要策略 |

---

## 八、关键技术术语汇总

| 术语 | 定义 | 相关框架 |
|------|------|---------|
| **add_messages Reducer** | 消息追加的显式语义声明 | LangGraph |
| **Channel Version** | BSP 调度中的版本号 | LangGraph |
| **Checkpoint** | 图执行快照（state + channel_versions + metadata） | LangGraph |
| **PreFlight Compression** | 循环前 Token 估算，超阈值触发摘要 | hermes-agent |
| **MemoryProvider ABC** | 插件式记忆后端接口 | hermes-agent |
| **State Delta** | ADK 中的增量状态更新 | ADK |
| **BaseMemoryService** | 跨会话语义检索的抽象接口 | ADK |
| **AGENTS.md** | 以 Markdown 文件为载体的持久化记忆 | DeepAgents |
| **BaseChatMessageHistory** | 对话历史持久化抽象接口 | LangChain |

---

## 九、对 MyReactAgent Phase 3 的关键建议

1. **Short-term**：采用 LangGraph 的 Reducer 模式，显式声明消息追加语义
2. **Long-term**：参考 ADK 的 `BaseMemoryService` ABC（可插拔向量后端）
3. **注入策略**：Pre-loop Top-3 + 动态召回双轨制（参考 hermes-agent）
4. **截断保护**：保留 System Prompt + 首尾 N 条 + 所有 tool_calls（参考 hermes-agent `context_compressor.py`）
5. **元数据必需**：`user_id` / `session_id` / `timestamp` 强制字段
6. **接口设计**：`BaseMemoryService` 抽象 + `InMemoryMemoryService` 内置默认实现
