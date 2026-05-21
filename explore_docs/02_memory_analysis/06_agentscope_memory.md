# AgentScope 框架 Memory 实现深度源码分析报告

> **分析框架**：AgentScope（`reference_projects/agentscope`）  
> **分析日期**：2026-05-12  
> **核心结论**：AgentScope 提供完整的多后端 Working Memory + 插件式 Long-term Memory 双层架构，Mark 系统是其独特的消息管理机制，内置自动压缩支持超长对话

---

## 一、框架定位与 Memory 设计哲学

AgentScope 是阿里巴巴开源的多智能体框架，其 Memory 系统设计遵循以下核心理念：

- **分层存储架构**：将短期记忆（Working Memory）与长期记忆（Long-term Memory）分离
- **灵活后端支持**：InMemory、Redis、SQLite/PostgreSQL、Tablestore（阿里云）
- **异步优先设计**：所有内存操作采用异步接口
- **消息标记系统**：通过 Mark 机制对消息进行灵活分类和管理
- **自动压缩机制**：支持动态压缩历史消息以应对 Token 溢出

---

## 二、Memory 系统架构

**整体分层结构：**

```
┌─────────────────────────────────────────┐
│         Agent (ReActAgent)               │
├─────────────────────────────────────────┤
│  ├─ Working Memory（短期）               │
│  │   ├─ InMemoryMemory（内存）            │
│  │   ├─ RedisMemory（分布式缓存）         │
│  │   ├─ AsyncSQLAlchemyMemory（数据库）   │
│  │   └─ TablestoreMemory（云存储+向量）   │
│  │                                       │
│  └─ Long-term Memory（长期）             │
│      ├─ Mem0LongTermMemory              │
│      └─ ReMeLongTermMemory              │
│          ├─ ReMePersonalMemory          │
│          ├─ ReMeTaskMemory              │
│          └─ ReMeToolMemory              │
└─────────────────────────────────────────┘
```

**核心类继承关系：**

```python
class MemoryBase(StateModule):
    """所有 Working Memory 实现的基类"""
    async def add(...)
    async def delete(...)
    async def get_memory(...)
    async def update_messages_mark(...)

class LongTermMemoryBase(StateModule):
    """所有 Long-term Memory 实现的基类"""
    async def record(...)
    async def retrieve(...)
    async def record_to_memory(...)     # 作为工具函数供 Agent 调用
    async def retrieve_from_memory(...) # 作为工具函数供 Agent 调用
```

---

## 三、InMemoryMemory（短期记忆基础实现）

```python
class InMemoryMemory(MemoryBase):
    def __init__(self) -> None:
        super().__init__()
        # 核心数据结构：消息+标记的元组列表
        self.content: list[tuple[Msg, list[str]]] = []
        self.register_state("content")
```

### 3.1 add() 方法——支持去重和批量添加

```python
async def add(
    self,
    memories: Msg | list[Msg] | None,
    marks: str | list[str] | None = None,
    allow_duplicates: bool = False,
    **kwargs: Any,
) -> None:
    if isinstance(memories, Msg):
        memories = [memories]
    if marks is None:
        marks = []
    elif isinstance(marks, str):
        marks = [marks]

    if not allow_duplicates:
        existing_ids = {msg.id for msg, _ in self.content}
        memories = [msg for msg in memories if msg.id not in existing_ids]

    for msg in memories:
        self.content.append((deepcopy(msg), deepcopy(marks)))
```

### 3.2 get_memory() 方法——灵活过滤

```python
async def get_memory(
    self,
    mark: str | None = None,
    exclude_mark: str | None = None,
    prepend_summary: bool = True,
    **kwargs: Any,
) -> list[Msg]:
    filtered_content = [
        (msg, marks) for msg, marks in self.content
        if mark is None or mark in marks
    ]
    if exclude_mark is not None:
        filtered_content = [
            (msg, marks) for msg, marks in filtered_content
            if exclude_mark not in marks
        ]
    # 可选地前缀压缩摘要
    if prepend_summary and self._compressed_summary:
        return [
            Msg("user", self._compressed_summary, "user"),
            *[msg for msg, _ in filtered_content],
        ]
    return [msg for msg, _ in filtered_content]
```

### 3.3 update_messages_mark() 方法——统一标记管理

```python
async def update_messages_mark(
    self,
    new_mark: str | None,
    old_mark: str | None = None,
    msg_ids: list[str] | None = None,
) -> int:
    for idx, (msg, marks) in enumerate(self.content):
        if msg_ids is not None and msg.id not in msg_ids:
            continue
        if old_mark is not None and old_mark not in marks:
            continue

        if new_mark is None:
            if old_mark in marks:
                marks.remove(old_mark)
        else:
            if old_mark is not None and old_mark in marks:
                marks.remove(old_mark)
            if new_mark not in marks:
                marks.append(new_mark)

        self.content[idx] = (msg, marks)
```

---

## 四、RedisMemory（分布式实现）

```python
class RedisMemory(MemoryBase):
    """Redis-based memory with session and user isolation"""

    SESSION_KEY = "user_id:{user_id}:session:{session_id}:messages"
    MARK_KEY = "user_id:{user_id}:session:{session_id}:mark:{mark}"
    MESSAGE_KEY = "user_id:{user_id}:session:{session_id}:msg:{msg_id}"
    MARKS_INDEX_KEY = "user_id:{user_id}:session:{session_id}:marks_index"
```

**数据结构设计：**
- `SESSION_KEY`（Redis List）：存储消息 ID 的有序列表，保证消息顺序
- `MESSAGE_KEY`（Redis String）：存储完整的消息 JSON 数据
- `MARK_KEY`（Redis List）：存储具有特定标记的消息 ID
- `MARKS_INDEX_KEY`（Redis Set）：快速查找所有标记名称

**关键优化：**
```python
# 批量操作（避免 N+1 问题）
msg_keys = [self._get_message_key(msg_id) for msg_id in msg_ids]
msg_data_list = await self._client.mget(msg_keys)

# 管道执行（保证原子性）
pipe = self._client.pipeline()
# ... 多个 Redis 操作
await pipe.execute()

# TTL 管理（支持滑动过期）
if self.key_ttl is not None:
    await self._refresh_session_ttl(pipe=pipe)
```

---

## 五、AsyncSQLAlchemyMemory（数据库实现）

**三表设计：**

```python
class AsyncSQLAlchemyMemory(MemoryBase):

    class MessageTable(Base):
        id = Column(String(255), primary_key=True)  # "{user_id}-{session_id}-{msg_id}"
        msg = Column(JSON, nullable=False)
        session_id = Column(String(255), ForeignKey("session.id"))
        index = Column(BigInteger, nullable=False, index=True)  # 消息顺序

    class MessageMarkTable(Base):
        msg_id = Column(String(255), ForeignKey("message.id", ondelete="CASCADE"))
        mark = Column(String(255))
        # 联合主键保证标记唯一性

    class SessionTable(Base):
        id = Column(String(255), primary_key=True)
        user_id = Column(String(255), ForeignKey("users.id"))
        messages = relationship("MessageTable", back_populates="session")
```

**并发控制：**
```python
self._lock = asyncio.Lock()

@asynccontextmanager
async def _write_session(self) -> AsyncIterator[None]:
    async with self._lock:
        try:
            yield
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
```

---

## 六、TablestoreMemory（云原生 + 向量检索）

```python
class TablestoreMemory(MemoryBase):
    def __init__(
        self,
        end_point: str,
        instance_name: str,
        access_key_id: str,
        access_key_secret: str,
        user_id: str = "default",
        session_id: str = "default",
        table_name: str = "agentscope_memory",
        embedding_field: str = "embedding",
        vector_dimension: int = 0,  # 0 表示不使用向量
        **kwargs: Any,
    ) -> None:
        self._knowledge_store = AsyncKnowledgeStore(
            tablestore_client=self._tablestore_client,
            vector_dimension=self._vector_dimension,
        )
```

**特点**：
- 支持多租户隔离（通过 `tenant_id`）
- 支持可选的向量检索（用于语义搜索）
- 支持元数据过滤（marks_json 字段）
- 仅支持阿里云 Tablestore

---

## 七、Memory 与 Agent 的集成（ReActAgent）

```python
class ReActAgent(ReActAgentBase):
    def __init__(
        self,
        name: str,
        sys_prompt: str,
        model: ChatModelBase,
        formatter: FormatterBase,
        memory: MemoryBase | None = None,
        long_term_memory: LongTermMemoryBase | None = None,
        **kwargs: Any,
    ) -> None:
        self.memory = memory or InMemoryMemory()  # 默认 InMemoryMemory
        self.long_term_memory = long_term_memory
```

**Memory 的五个关键用途：**

```python
async def reply(self, msg: Msg | list[Msg] | None = None) -> Msg:
    # 1. 立即记录输入消息
    await self.memory.add(msg)

    # 2. 长期记忆检索（如配置）
    await self._retrieve_from_long_term_memory(msg)

    # 3. 推理-行动循环中持续记录中间状态
    for _ in range(self.max_iters):
        await self._compress_memory_if_needed()
        msg_reasoning = await self._reasoning(tool_choice)
        # ...

    # 4. 标记和清理临时提示
    msg_hint = Msg("user", "<system-hint>Now generate...</system-hint>", "user")
    await self.memory.add(msg_hint, marks=_MemoryMark.HINT)
    # ... 处理 ...
    await self.memory.delete_by_mark(mark=_MemoryMark.HINT)
```

**内置 Mark 枚举：**
```python
class _MemoryMark(str, Enum):
    HINT = "hint"              # 临时提示，用后删除
    COMPRESSED = "compressed"  # 已压缩的消息
```

---

## 八、自动内存压缩机制

```python
async def _compress_memory_if_needed(self) -> None:
    # 获取未压缩的消息
    to_compressed_msgs = await self.memory.get_memory(
        exclude_mark=_MemoryMark.COMPRESSED,
    )

    # 保持最近 N 条消息不压缩（智能消息选择，考虑工具调用/结果对）
    # ... 选择逻辑 ...

    # 计算 Token 数
    n_tokens = await self.compression_config.agent_token_counter.count(prompt)

    if n_tokens > self.compression_config.trigger_threshold:
        # 调用压缩模型生成摘要
        res = await compression_model(compression_prompt, structured_model=SummarySchema)

        # 更新压缩摘要
        await self.memory.update_compressed_summary(formatted_summary)

        # 标记为已压缩
        await self.memory.update_messages_mark(
            msg_ids=[_.id for _ in to_compressed_msgs],
            new_mark=_MemoryMark.COMPRESSED,
        )
```

**压缩配置：**
```python
compression_config = ReActAgent.CompressionConfig(
    enable=True,
    agent_token_counter=token_counter,
    trigger_threshold=2000,  # 超过 2000 tokens 触发压缩
    keep_recent=3,           # 保持最近 3 条消息不压缩
    compression_model=compression_model,
)
```

---

## 九、多 Agent 场景下的 Memory 共享

**严格隔离（默认）：**
```python
# RedisMemory 的键空间隔离
SESSION_KEY = "user_id:{user_id}:session:{session_id}:messages"
```

**主动共享（可选）：**
```python
# 多个 Agent 共享同一 RedisMemory 实例
shared_memory = RedisMemory(
    session_id="shared_session", user_id="team_workspace",
    host="redis.example.com"
)
agent1 = ReActAgent(name="agent1", memory=shared_memory, ...)
agent2 = ReActAgent(name="agent2", memory=shared_memory, ...)
```

**通过 Mark 实现逻辑分区：**
```python
await agent1.memory.add(msg, marks="agent1_context")
agent2_msgs = await agent2.memory.get_memory(mark="agent2_context")
```

---

## 十、向量检索支持

**Mem0LongTermMemory（完整向量检索）：**

```python
class Mem0LongTermMemory(LongTermMemoryBase):
    """使用 mem0 库进行向量搜索的长期记忆"""
    def __init__(
        self,
        model: ChatModelBase,
        embedding_model: EmbeddingModelBase,
        vector_store_config: VectorStoreConfig | None = None,
        **kwargs: Any,
    ) -> None:
        # 支持 QDRANT、Pinecone 等向量数据库
```

**ReMeLongTermMemory（细粒度分类）：**
- `ReMePersonalMemory`：个人偏好记忆
- `ReMeTaskMemory`：任务相关记忆
- `ReMeToolMemory`：工具使用记忆

---

## 十一、代码示例

```python
# 基础 Memory 操作
memory = InMemoryMemory()
msg1 = Msg("user", "Hello, agent!", role="user")
await memory.add([msg1], marks="important")
all_msgs = await memory.get_memory()
without_hints = await memory.get_memory(exclude_mark="hint")

# Redis 分布式内存
memory = RedisMemory(
    session_id="conversation_123",
    user_id="user_456",
    host="localhost",
    key_ttl=3600  # 1 小时过期
)

# 数据库 Memory
engine = create_async_engine("postgresql+asyncpg://user:password@localhost/agentscope")
memory = AsyncSQLAlchemyMemory(engine_or_session=engine,
                               session_id="session_789", user_id="user_123")

# 带压缩的 ReActAgent
agent = ReActAgent(
    name="agent_with_compression",
    sys_prompt="You are a helpful assistant.",
    model=model,
    formatter=formatter,
    memory=InMemoryMemory(),
    compression_config=compression_config,
)
```

---

## 十二、优缺点分析

**Working Memory 对比：**

| 实现 | 优点 | 缺点 |
|------|------|------|
| InMemoryMemory | 简单、快速、无外部依赖 | 不持久化、内存受限 |
| RedisMemory | 分布式、多租户、TTL 支持、高性能 | 需要 Redis 服务、网络开销 |
| AsyncSQLAlchemyMemory | 持久化、支持多数据库、事务一致性 | 较慢、并发写需要锁 |
| TablestoreMemory | 云原生、向量搜索、高可扩展性 | 仅支持阿里云 |

**Long-term Memory 对比：**

| 实现 | 优点 | 缺点 |
|------|------|------|
| Mem0LongTermMemory | 完整向量搜索、多后端支持 | 依赖 mem0 库、外部服务 |
| ReMeLongTermMemory | 细粒度分类（Personal/Task/Tool） | 需要 reme-ai 库、配置复杂 |

**Mark 系统评价：**
- ✅ 灵活表达消息语义，支持多个标记、动态添加删除
- ✅ Redis 实现下 O(1) 标记检索
- ❌ 标记数量过多时难以管理，需要统一规范

**总结亮点：**
1. 唯一内置**多后端 Working Memory**选项（InMemory/Redis/SQL/Tablestore）的框架
2. **Mark 标记系统**独特，支持消息语义标注和精细过滤
3. **自动 Token 压缩**内置于 ReActAgent，支持超长对话
4. **异步优先**设计，充分利用现代 Python 异步框架
