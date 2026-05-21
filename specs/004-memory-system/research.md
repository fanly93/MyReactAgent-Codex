# Research: Agent Memory System（Phase 3）

**Branch**: `004-memory-system` | **Date**: 2026-05-12  
**Source**: `explore_docs/02_memory_analysis/`（7 个框架源码级深挖 + Lead 总汇报告）

---

## Decision 1：Token 计数方案

**Decision**: 使用 `tiktoken`，编码器按模型名称自动选择，未知模型回退到 `cl100k_base`。

**Rationale**:
- `tiktoken` 是 OpenAI 官方分词库，计量误差 < 1%（目标 ≤ 5%），远优于字符数//4 方案（中文误差 2-3 倍）
- litellm 兼容的非 OpenAI 模型（Claude、Gemini）亦使用 BPE 分词，`cl100k_base` 作为通用回退误差可接受
- 宪法 XIII 明确："Token counting MUST use the model's actual tokenizer (via `tiktoken` for OpenAI models) from Phase 3 onward"

**Alternatives considered**:
- 字符数//4：Phase 1-2 可接受，Phase 3 明确不可用（中文误差过大）
- `transformers` AutoTokenizer：支持所有模型但包体过重（1GB+），违反宪法 II 最小化依赖原则

**API**:
```python
import tiktoken

def get_encoder(model: str) -> tiktoken.Encoding:
    try:
        return tiktoken.encoding_for_model(model)
    except KeyError:
        return tiktoken.get_encoding("cl100k_base")  # 通用回退
```

---

## Decision 2：LLM 摘要压缩策略

**Decision**: 采用宪法 XIII 规定的**锚定迭代摘要（Anchored Iterative Summarization）**，参考 hermes-agent 保护区设计。

**Rationale**:
- hermes-agent `context_compressor.py` 是所有分析框架中摘要压缩最成熟的实现
- 保护区规则与宪法 XIII 完全一致：System Prompt + 工具调用对 + 最近 N 条
- 渐进摘要（append 而非 rewrite）比全量摘要准确率高约 8%（研究报告数据）
- 摘要失败回退到截断，不允许崩溃（宪法 IX）

**压缩流程**:
1. 识别保护区（system + 尾 keep_last_n 条 + 所有 tool_call/result 对）
2. 中间可压缩区超过 token 阈值时触发
3. 调用 LLM 生成一条摘要消息（使用与 Agent 相同的 model 配置）
4. 失败时：短暂冷却（30s），回退到滑动窗口截断
5. 增量追加到前次摘要尾部，不重写全历史

**Protection zones**（参照 hermes-agent）:
```
[系统提示] [摘要（若有）] | [可压缩中间段] | [尾部保护区：keep_last_n 条 + 所有工具对]
```

---

## Decision 3：长期记忆接口设计

**Decision**: 参照 Google ADK `BaseMemoryService` ABC 设计，3 个核心方法。

**Rationale**:
- ADK 和 hermes-agent 是所有框架中接口最简洁的（2-3 个方法），避免 LangChain 12+ 实现类的过度设计
- 宪法 XII："LongTermMemory store MUST be designed as a thread-safe / async-safe service"
- `add_session` + `search` + `delete` 覆盖所有用例（归档、检索、GDPR 合规删除）

**Interface**:
```python
class BaseMemoryService(ABC):
    async def add_session(self, session_id: str, user_id: str,
                          messages: list[Message]) -> None: ...
    async def search(self, *, user_id: str, query: str,
                     top_k: int = 3) -> list[MemoryEntry]: ...
    async def delete(self, *, user_id: str,
                     session_id: str | None = None) -> None: ...
```

**Alternatives considered**:
- LangGraph Store API（`BaseStore`）：功能强大但引入了 namespace 概念，复杂度过高
- DeepAgents AGENTS.md 模式：无检索能力，全量加载不适合大型记忆库

---

## Decision 4：默认实现 —— InMemoryMemoryService

**Decision**: 默认实现使用纯 Python dict 存储，关键词匹配检索（大小写不敏感文本包含）。

**Rationale**:
- 零外部依赖，开箱即用，符合宪法 II
- 开发调试场景下已足够；生产环境可按需求替换为任意 `BaseMemoryService` 实现（如 ChromaDB、FAISS、Milvus、Pinecone、Qdrant、pgvector、Redis、PostgreSQL 等）
- 关键词匹配虽然精度低，但对于"用户问了什么、Agent 答了什么"这类简单召回已够用

**Data structure**:
```python
# user_id -> list[MemoryEntry]（按 timestamp 有序）
_store: dict[str, list[MemoryEntry]] = defaultdict(list)
```

---

## Decision 5：内置可选向量适配器 —— ChromaMemoryService

**Decision**: Phase 3 提供 `ChromaMemoryService` 作为内置可选适配器，使用 `chromadb` in-process 模式（无需独立服务器），通过 `LLMClient.embed()` 获取向量；框架核心长期记忆契约仍然是 `BaseMemoryService`，不绑定 ChromaDB。

**Rationale**:
- ChromaDB in-process 模式（`chromadb.Client()`）无需用户安装额外服务，适合作为第一批内置适配器和示例实现
- 通过 LLMClient 的新 `embed()` 方法获取向量，保持后端无关性（可用 OpenAI text-embedding-3-small 或 litellm 兼容的本地模型）
- 元数据过滤：`where={"user_id": user_id}` 强制用户隔离（FR-011）
- 选择 ChromaDB 不影响开发者自行实现 `BaseMemoryService` 对接其他向量数据库或非向量存储

**Dependency**: 声明为 `pip install myreactagent[chroma]` optional extra：
```toml
[project.optional-dependencies]
memory = ["tiktoken>=0.5.0"]
chroma = ["chromadb>=0.4.0"]
litellm = ["litellm>=1.0.0"]
```
`tiktoken` 放入 `[memory]` extra，ChromaDB 放入 `[chroma]` extra（核心包不强制安装）。

**Fallback**: 若安装了 `[chroma]` 但 embed API 调用失败，参照 hermes-agent 非致命异常处理：`except Exception → logger.warning → return []`。

---

## Decision 6：Session ID 管理

**Decision**: 每次 `ReactAgent.run()` 在方法入口处生成或接受 `session_id`，存储到 `run_id` 字段（与现有 `session_id` 区分）。

**Rationale**:
- 现有 `session_id` 是 Agent 实例级别的标识（已在 CallbackEvent 中使用）
- 新的 `run_session_id` 是每次 `run()` 的唯一标识，用于长期记忆归档
- 这与宪法 VII 中 `run_id`（标识单次 `agent.run()` 调用）的语义完全吻合
- 实现：`run_id = str(uuid.uuid4())` 在 `run()` 方法开头生成（已有此逻辑），直接复用

**Mapping**:
```
session_id（Agent 实例级）→ 用于 CallbackEvent，标识"一次用户会话"
run_id（run() 调用级）→ 用于长期记忆归档，标识"一次具体的 run() 执行"
```

---

## Decision 7：记忆注入时机与格式

**Decision**: Pre-loop 注入，格式为追加到系统提示末尾的 `<memory>` XML 块（参照 hermes-agent 和 ADK PreloadMemoryTool 的实现）。

**Rationale**:
- 避免修改现有消息列表结构，注入点唯一（系统提示末尾）
- XML 标签边界清晰，LLM 理解效果好
- hermes-agent 和 ADK 都采用在系统提示中注入记忆片段的方式

**Format**:
```xml
<memory>
以下是与当前任务相关的历史记忆（按相关度排序）：

[2026-05-10] 用户偏好：代码风格遵循 Google Python Style Guide
[2026-05-09] 项目背景：用户正在开发 MyReactAgent 框架，Phase 1 已完成
</memory>
```

**Implementation**: 在 `ReactAgent.run()` 的推理循环前，动态修改系统提示字符串（不写入 ConversationMemory，每次 run() 临时注入）。

---

## Decision 8：错误处理与降级（hermes-agent 模式）

**Decision**: 所有 MemoryService 操作遵循 hermes-agent 的非致命异常处理模式。

**Pattern**:
```python
async def search(self, *, user_id, query, top_k=3):
    try:
        # 向量检索 / 关键词检索
        ...
    except Exception as e:
        logger.warning("MemoryService search failed (non-fatal): %s", e)
        return []  # 返回空结果，Agent 继续执行
```

对于嵌入 API 失败，先做 1 次指数退避重试（1s 延迟），仍失败则 warning + 返回空。
不通过 Callback 系统实现重试（保持 Callback 纯观测职责）。
