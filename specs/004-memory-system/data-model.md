# Data Model: Agent Memory System（Phase 3）

**Branch**: `004-memory-system` | **Date**: 2026-05-12

---

## 实体关系概览

```
ReactAgent
  │
  ├─── ConversationMemory (1:1，per Agent 实例的短期对话历史)
  │         └── Message[] (有序消息列表)
  │
  ├─── TokenCounter (1:1，注入到 ConversationMemory 和 ToolRegistry)
  │
  └─── BaseMemoryService (0:1，可选长期记忆服务；唯一稳定存储契约)
            ├── InMemoryMemoryService  (默认实现)
            ├── ChromaMemoryService   (内置可选 ChromaDB 适配器，需安装 [chroma] extra)
            └── CustomMemoryService   (开发者自定义，可接入任意存储)
                      └── MemoryEntry[] (向量化存储)
```

---

## 1. TokenCounter

**文件**: `myreactagent/memory/token_counter.py`  
**依赖**: `tiktoken`（optional，声明在 `[memory]` extra）  
**职责**: 为截断决策提供精确 token 计量

```python
class TokenCounter:
    model: str                    # 对应模型名称，用于选择编码器
    _encoder: tiktoken.Encoding   # 缓存的编码器实例

    def count(self, text: str) -> int:
        """计量单段文本的 token 数。"""

    def count_message(self, message: Message) -> int:
        """计量单条消息的 token 数（含 role overhead）。"""

    def count_messages(self, messages: list[Message]) -> int:
        """计量消息列表的总 token 数。"""

    def truncate_to_tokens(self, text: str, max_tokens: int,
                           keep_head: bool = True) -> tuple[str, bool]:
        """截断文本到指定 token 数，返回 (截断后文本, 是否发生截断)。"""
```

**Token overhead per message** (OpenAI 格式，参照 OpenAI Cookbook):
```
每条消息固定开销: 4 tokens（<im_start>role\n content<im_end>\n）
tool_calls 字段: 按 JSON 序列化内容计量
每次请求固定追加: 3 tokens（<im_start>assistant\n）
```

**降级策略**: 若 `tiktoken` 未安装，回退到 `len(text) // 3`（中文字符按 1.5 tokens 估算，比现有 //4 更准确），并在初始化时输出一次 warning。

---

## 2. ConversationMemory（升级）

**文件**: `myreactagent/memory/conversation.py`（在现有实现基础上升级）  
**变更**: 新增 `max_tokens` + `token_counter` + `strategy` + 摘要相关字段

```python
class ConversationMemory:
    # 现有参数（保留，向后兼容）
    max_messages: int = 20
    keep_last_n: int = 6

    # Phase 3 新增参数
    max_tokens: int | None = None           # None 表示不启用 token 截断
    token_counter: TokenCounter | None = None
    strategy: Literal["sliding_window", "summarize"] = "sliding_window"
    summarizer: ContextSummarizer | None = None  # strategy="summarize" 时必须注入

    # 内部状态
    _messages: list[Message]
    _summary: str | None = None             # 当前累积摘要文本（summarize 模式）
    _last_add_overflowed: bool = False
```

**截断优先级**（任一条件满足即触发）:
1. `len(non_system_messages) > max_messages`（现有逻辑）
2. `token_counter.count_messages(messages) > max_tokens`（新增）

**生命周期与归档边界**:
- `ConversationMemory` 继续作为 `ReactAgent` 实例级短期历史，保留同一 Agent 对象内的多轮上下文，保持 Phase 2 行为兼容。
- 每次 `run()` / `arun()` 会记录本次调用开始前的消息游标；长期记忆归档只归档本次 run 新增消息，不重复归档历史消息。
- `run_session_id` 仅用于长期记忆条目的 `session_id` 字段；不改变 `CallbackEvent.session_id` 的 Agent 实例级语义。

**截断保护规则**（宪法 XIII，现有逻辑已实现，Phase 3 延伸到 token 维度）:
- `role=system` 永远保留
- 所有 `tool_call + tool_result` 原子对整体保留
- 最近 `keep_last_n` 轮完整对话保留
- 若保护区自身已经超过 `max_tokens`，本次截断允许暂时超出 token 上限并发出 warning 事件；不得拆分 system prompt、工具调用原子对或最近 N 轮保护区。

---

## 3. ContextSummarizer

**文件**: `myreactagent/memory/compression/summarizer.py`（新建）  
**依赖**: `LLMClient`（注入）  
**职责**: 对保护区外的中间历史生成增量 LLM 摘要

```python
class ContextSummarizer:
    llm: LLMClient                  # 使用与 Agent 相同的 LLM 配置
    max_summary_tokens: int = 500   # 每次摘要的最大 token 数
    cooldown_seconds: int = 30      # 摘要失败后的冷却期时长（可通过构造参数配置）
    _cooldown_until: float = 0.0    # 冷却截止时间戳（内部状态，不可外部配置）

    async def summarize(
        self,
        messages_to_compress: list[Message],
        existing_summary: str | None = None,
    ) -> str | None:
        """
        生成增量摘要。
        - 失败时返回 None（触发回退到滑动窗口截断）
        - 冷却期内跳过摘要，直接返回 None
        """
```

**摘要 Prompt 模板**:
```
以下是需要压缩的历史对话片段：
{messages_text}

{existing_summary and f"已有摘要：{existing_summary}"}

请生成简洁的增量摘要，保留关键信息、决策和工具调用结果，忽略重复内容。
摘要应不超过 {max_summary_tokens} tokens。
```

---

## 4. MemoryEntry

**文件**: `myreactagent/schemas/memory.py`（新建）  
**依赖**: `pydantic` v2（现有依赖）

```python
class MemoryEntry(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    content: str                    # 消息摘要或关键片段文本
    user_id: str                    # 所属用户（强制隔离键）
    session_id: str                 # 来源会话（对应 run_id）
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)

    # 验证
    @field_validator("user_id", "session_id")
    @classmethod
    def must_not_be_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("user_id and session_id must not be empty")
        return v
```

**content 生成策略**（`add_session` 时）:
- 默认：将本次 run() 的消息列表序列化为文本（`role: content` 格式）
- 可选：先经过 `ContextSummarizer` 压缩再存储（减少存储体积，提升检索精度）

---

## 5. BaseMemoryService

**文件**: `myreactagent/memory/service/base.py`（新建）

`BaseMemoryService` 是长期记忆系统唯一稳定契约。框架核心、`ReactAgent` 和 `RecallMemoryTool` 只依赖该抽象，不依赖任何具体向量数据库。开发者可以通过实现该接口接入 ChromaDB、FAISS、Milvus、Pinecone、Qdrant、pgvector、Redis、PostgreSQL、对象存储或自定义检索系统。

```python
class BaseMemoryService(ABC):

    @abstractmethod
    async def add_session(
        self,
        session_id: str,
        user_id: str,
        messages: list[Message],
    ) -> None:
        """归档一次会话的消息到长期记忆。"""

    @abstractmethod
    async def search(
        self,
        *,
        user_id: str,
        query: str,
        top_k: int = 3,
    ) -> list[MemoryEntry]:
        """语义检索相关记忆，MUST 强制 user_id 过滤。"""

    @abstractmethod
    async def delete(
        self,
        *,
        user_id: str,
        session_id: str | None = None,
    ) -> None:
        """删除用户记忆（GDPR 合规）。内置实现必须覆盖。"""
        ...
```

---

## 6. InMemoryMemoryService

**文件**: `myreactagent/memory/service/in_memory.py`（新建）  
**依赖**: 无外部依赖  
**检索**: 关键词包含匹配（大小写不敏感）

```python
class InMemoryMemoryService(BaseMemoryService):
    _store: dict[str, list[MemoryEntry]]  # user_id -> entries（按 timestamp 排序）

    async def add_session(...) -> None:
        # 将 messages 序列化为 content 文本
        # 创建 MemoryEntry 并 append 到 _store[user_id]

    async def search(*, user_id, query, top_k=3) -> list[MemoryEntry]:
        # 从 _store[user_id] 中过滤包含 query 关键词的条目
        # 按 timestamp 倒序返回前 top_k 条
        # user_id 不存在时返回 []

    async def delete(*, user_id, session_id=None) -> None:
        # session_id=None: 删除该用户所有记忆
        # session_id 非 None: 删除该会话的记忆
```

---

## 7. ChromaMemoryService

**文件**: `myreactagent/memory/service/chroma.py`（新建，可选）  
**依赖**: `chromadb>=0.4.0`（optional `[chroma]` extra）
**检索**: 余弦相似度向量检索 + `user_id` 元数据过滤

`ChromaMemoryService` 是官方内置的可选 ChromaDB 适配器，用于展示 `BaseMemoryService` 的向量检索实现方式。它不是长期记忆的唯一实现，也不是框架核心依赖。

```python
class ChromaMemoryService(BaseMemoryService):
    _client: chromadb.Client          # in-process 客户端
    _collection: chromadb.Collection  # 单一集合，所有用户共享，元数据过滤隔离
    _llm: LLMClient                   # 用于生成嵌入向量

    async def add_session(...) -> None:
        # 1. 将 messages 序列化为 content
        # 2. 调用 _llm.embed(content) 获取向量（失败时 warning + 跳过）
        # 3. chromadb.add(documents=[content], embeddings=[vec],
        #                metadatas=[{"user_id": user_id, "session_id": session_id, ...}])

    async def search(*, user_id, query, top_k=3) -> list[MemoryEntry]:
        # 1. 调用 _llm.embed(query)（失败时 warning + return []）
        # 2. chromadb.query(query_embeddings=[vec], n_results=top_k,
        #                   where={"user_id": user_id})  # 强制 user_id 过滤
        # 3. 构造 MemoryEntry 列表返回

    async def delete(*, user_id, session_id=None) -> None:
        # 使用 where={"user_id": user_id, ...} 删除指定用户范围内记忆
        # session_id=None 删除该用户所有记忆；否则只删除指定会话
```

---

## 8. ReactAgent 新增字段（升级）

**文件**: `myreactagent/agent/react.py`

```python
class ReactAgent:
    # 新增构造参数
    memory_service: BaseMemoryService | None = None  # 长期记忆服务
    auto_archive: bool = True                         # run() 完成后自动归档
    user_id: str = "anonymous"                        # 用户标识

    # run()/arun()/run_stream()/arun_stream() 均新增 run_session_id 参数
    async def arun(
        self,
        user_message: str,
        run_session_id: str | None = None,  # None 时自动生成（复用现有 run_id）
    ) -> str:
        start_index = len(self._memory.get_messages())
        # Pre-loop: 检索并注入长期记忆（若配置了 memory_service）
        # 推理循环（现有逻辑）
        # Post-loop: auto_archive=True 时归档本次 run 新增消息到长期记忆

    async def _inject_long_term_memories(
        self, user_message: str, run_id: str
    ) -> str:
        """检索 Top-K 记忆，返回注入到系统提示的 <memory> 块文本。"""

    async def _archive_session(
        self, run_id: str, new_messages: list[Message]
    ) -> None:
        """归档本次 run() 的消息到长期记忆服务。"""
```

---

## 9. BaseCallbackHandler 新增钩子

**文件**: `myreactagent/callbacks/base.py`（修改）

```python
# 新增（Phase 3 Memory 事件）
def on_memory_search_start(self, event: CallbackEvent) -> None: pass
def on_memory_search_end(self, event: CallbackEvent) -> None: pass
def on_memory_add(self, event: CallbackEvent) -> None: pass
```

**事件 data 字段**:
```python
# on_memory_search_start
{"user_id": str, "query": str, "top_k": int}

# on_memory_search_end
{"user_id": str, "query": str, "results_count": int, "elapsed_ms": float}

# on_memory_add
{"user_id": str, "session_id": str, "messages_count": int}

# 记忆操作失败
# 通过现有 on_error 发出，保持 callback 纯观测：
# {"warning": True, "error_type": "MemoryServiceError", "error_message": str, "operation": str}
```

---

## 10. 工具层升级（DI-001）

**文件**: `myreactagent/tools/registry.py`（修改）  
**变更**: `execute()` 返回前对工具输出做 token-aware 截断

```python
# BaseTool 新增字段（myreactagent/tools/base.py）
max_output_tokens: int | None = None  # None 表示使用全局默认值

# ToolRegistry 新增配置
default_max_output_tokens: int = 2000  # 全局默认，约 8000 字符（对应 DI-001 的 8000 字符上限）

# 截断逻辑（在 execute() 返回前）
if token_counter and len_in_tokens > max_output_tokens:
    content = token_counter.truncate_to_tokens(content, max_output_tokens)
    content += f"\n[内容已截断：原始输出 {original_tokens} tokens，保留前 {max_output_tokens} tokens]"
```
