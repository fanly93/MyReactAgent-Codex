# Google ADK-Python Memory 框架深度源码分析报告

> **分析框架**：Google ADK-Python（`reference_projects/adk-python`）  
> **分析日期**：2026-05-12  
> **核心结论**：ADK 采用双层记忆架构（Session 短期 + MemoryService 长期），支持 Vertex AI RAG 语义检索，State Delta 机制实现精细化状态管理

---

## 一、框架定位与 Memory 设计哲学

Google ADK（Agent Development Kit）-Python 是面向 AI Agent 开发的框架，其 Memory 系统设计遵循以下理念：

- **分层记忆架构**：区分短期记忆（Session）和长期记忆（MemoryService）
- **生产级可扩展性**：支持多种存储后端（内存、Vertex AI RAG、Memory Bank）
- **事件驱动模型**：通过 Event 事件流记录和管理交互历史
- **语义搜索优先**：支持基于自然语言查询的记忆检索
- **多租户设计**：内置 app_name + user_id 隔离

---

## 二、Memory 系统分层架构

```
┌─────────────────────────────────────────────────┐
│         Agent 执行层 (Context API)               │
│  - add_session_to_memory()                       │
│  - search_memory()                               │
│  - add_events_to_memory()                        │
└───────────────────┬─────────────────────────────┘
                    │
        ┌───────────┴────────────┐
        │                        │
        ▼                        ▼
   ┌────────────┐          ┌──────────────┐
   │ 短期记忆   │          │  长期记忆    │
   ├────────────┤          ├──────────────┤
   │ Session    │          │ Memory       │
   │ Service    │          │ Service      │
   │ (当前交互) │          │ (跨会话)     │
   └────┬───────┘          └──────┬───────┘
        │                         │
        ▼                         ▼
   ┌────────────┐          ┌──────────────┐
   │ Session    │          │ 存储后端     │
   │ State      │          │ - InMemory   │
   │ Events     │          │ - VertexAI   │
   │ Artifacts  │          │ - Firestore  │
   └────────────┘          └──────────────┘
```

---

## 三、BaseMemoryService 抽象接口

**位置**：`src/google/adk/memory/base_memory_service.py`

```python
class BaseMemoryService(ABC):
    """Base class for memory services."""

    @abstractmethod
    async def add_session_to_memory(self, session: Session) -> None:
        """Adds a session to the memory service.
        A session may be added multiple times during its lifetime.
        """

    @abstractmethod
    async def search_memory(
        self, *, app_name: str, user_id: str, query: str,
    ) -> SearchMemoryResponse:
        """Searches for sessions that match the query."""
```

**关键数据结构：**

```python
class SearchMemoryResponse(BaseModel):
    memories: list[MemoryEntry] = Field(default_factory=list)

class MemoryEntry(BaseModel):
    content: types.Content       # Google GenAI Content 对象
    custom_metadata: dict[str, Any] = Field(default_factory=dict)
    id: Optional[str] = None
    author: Optional[str] = None  # "user" 或 Agent 名称
    timestamp: Optional[str] = None  # ISO 8601 格式
```

---

## 四、InMemoryMemoryService 实现细节

**位置**：`src/google/adk/memory/in_memory_memory_service.py`

**核心数据结构：**

```python
class InMemoryMemoryService(BaseMemoryService):
    def __init__(self):
        self._lock = threading.Lock()
        # 多层嵌套：app/user -> session -> events
        self._session_events: dict[str, dict[str, list[Event]]] = {}
```

**add_session_to_memory 实现：**

```python
@override
async def add_session_to_memory(self, session: Session) -> None:
    user_key = _user_key(session.app_name, session.user_id)
    with self._lock:
        self._session_events[user_key] = self._session_events.get(user_key, {})
        # 只存储有内容的事件
        self._session_events[user_key][session.id] = [
            event for event in session.events
            if event.content and event.content.parts
        ]
```

**搜索实现（关键词匹配）：**

```python
@override
async def search_memory(self, *, app_name, user_id, query) -> SearchMemoryResponse:
    words_in_query = _extract_words_lower(query)  # 正则提取 [A-Za-z]+
    response = SearchMemoryResponse()

    for session_events in session_event_lists.values():
        for event in session_events:
            words_in_event = _extract_words_lower(
                ' '.join([part.text for part in event.content.parts if part.text])
            )
            # 任意查询词在事件中出现即匹配
            if any(query_word in words_in_event for query_word in words_in_query):
                response.memories.append(MemoryEntry(
                    content=event.content,
                    author=event.author,
                    timestamp=_utils.format_timestamp(event.timestamp),
                ))

    return response
```

**特点**：线程安全，但关键词匹配精度低，不适生产。

---

## 五、VertexAI RAG Memory 实现

**位置**：`src/google/adk/memory/vertex_ai_rag_memory_service.py`

**初始化参数：**

```python
class VertexAiRagMemoryService(BaseMemoryService):
    def __init__(
        self,
        rag_corpus: Optional[str] = None,  # projects/{}/locations/{}/ragCorpora/{}
        similarity_top_k: Optional[int] = None,
        vector_distance_threshold: float = 10,
    ):
```

**add_session_to_memory 流程：**

```python
async def add_session_to_memory(self, session: Session) -> None:
    with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".txt") as temp_file:
        output_lines = []
        for event in session.events:
            if not event.content or not event.content.parts:
                continue
            text_parts = [
                part.text.replace("\n", " ")
                for part in event.content.parts if part.text
            ]
            if text_parts:
                output_lines.append(json.dumps({
                    "author": event.author,
                    "timestamp": event.timestamp,
                    "text": ".".join(text_parts),
                }))
        temp_file.write("\n".join(output_lines))
        temp_file_path = temp_file.name

    # 上传到 Vertex AI RAG（display_name 编码了 app/user/session 元数据）
    for rag_resource in self._vertex_rag_store.rag_resources:
        rag.upload_file(
            corpus_name=rag_resource.rag_corpus,
            path=temp_file_path,
            display_name=_build_source_display_name(
                session.app_name, session.user_id, session.id
            ),
        )
    os.remove(temp_file_path)
```

**source_display_name 编码（用于多用户隔离）：**

```python
# 格式: "adk-memory-v1.<base64_app>.<base64_user>.<base64_session>"
def _build_source_display_name(app_name, user_id, session_id) -> str:
    return _SOURCE_DISPLAY_NAME_PREFIX + ".".join([
        _encode_source_display_name_part(app_name),
        _encode_source_display_name_part(user_id),
        _encode_source_display_name_part(session_id),
    ])
```

**search_memory 流程：**

1. 调用 RAG 向量搜索，返回相似文本片段
2. 解析 `source_display_name`，提取 app/user/session 信息
3. **多用户隔离检查**：`if source_app_name != app_name or source_user_id != user_id: continue`
4. 从 JSON 文本重建 Event 对象
5. 合并同一会话的事件并去重（按时间戳）

---

## 六、Session 管理系统

**Session 数据模型：**

```python
class Session(BaseModel):
    id: str
    app_name: str
    user_id: str
    state: dict[str, Any] = Field(default_factory=dict)
    events: list[Event] = Field(default_factory=list)
    last_update_time: float = 0.0
    _storage_update_marker: str | None = PrivateAttr(default=None)
```

**BaseSessionService 核心方法：**

```python
class BaseSessionService(abc.ABC):
    @abc.abstractmethod
    async def create_session(self, *, app_name, user_id,
                             state=None, session_id=None) -> Session: ...
    @abc.abstractmethod
    async def get_session(self, *, app_name, user_id, session_id,
                          config=None) -> Optional[Session]: ...
    @abc.abstractmethod
    async def delete_session(self, *, app_name, user_id, session_id) -> None: ...

    async def append_event(self, session: Session, event: Event) -> Event:
        """关键流程：
        1. 应用 temp: 作用域状态到内存会话
        2. 去掉 temp: 状态后再保存（不持久化临时状态）
        3. 更新会话状态
        4. 添加事件到列表
        """
```

---

## 七、InMemorySessionService 实现

**多层级状态管理架构：**

```python
class InMemorySessionService(BaseSessionService):
    def __init__(self):
        # 三层嵌套：app -> user -> session -> Session 对象
        self.sessions: dict[str, dict[str, dict[str, Session]]] = {}
        # 用户级状态：app -> user -> state_dict
        self.user_state: dict[str, dict[str, dict[str, Any]]] = {}
        # 应用级状态：app -> state_dict
        self.app_state: dict[str, dict[str, Any]] = {}
```

**状态分层设计：**

| 前缀 | 作用域 | 持久化 |
|-----|-------|-------|
| `app:` | 应用级，跨用户共享 | ✅ |
| `user:` | 用户级，跨会话共享 | ✅ |
| 无前缀 | 会话级 | ✅ |
| `temp:` | 临时，仅内存 | ❌ |

**状态合并逻辑（`_merge_state`）：**

```python
def _merge_state(self, app_name, user_id, copied_session) -> Session:
    # 合并应用状态
    if app_name in self.app_state:
        for key in self.app_state[app_name].keys():
            copied_session.state[State.APP_PREFIX + key] = self.app_state[app_name][key]
    # 合并用户状态
    if app_name in self.user_state and user_id in self.user_state[app_name]:
        for key in self.user_state[app_name][user_id].keys():
            copied_session.state[State.USER_PREFIX + key] = ...
    return copied_session
```

---

## 八、Memory 注入时机

**PreloadMemoryTool（被动工具，自动执行）：**

```python
async def process_llm_request(self, *, tool_context, llm_request) -> None:
    user_query = user_content.parts[0].text
    response = await tool_context.search_memory(user_query)

    memory_text_lines = []
    for memory in response.memories:
        if memory.timestamp:
            memory_text_lines.append(f'Time: {memory.timestamp}')
        if memory_text:
            memory_text_lines.append(
                f'{memory.author}: {memory_text}' if memory.author else memory_text
            )

    si = f"""The following content is from your previous conversations with the user.
<PAST_CONVERSATIONS>
{full_memory_text}
</PAST_CONVERSATIONS>
"""
    llm_request.append_instructions([si])
```

**LoadMemoryTool（主动工具，Agent 可调用）：**

```python
async def load_memory(query: str, tool_context: ToolContext) -> LoadMemoryResponse:
    search_memory_response = await tool_context.search_memory(query)
    return LoadMemoryResponse(memories=search_memory_response.memories)
```

**典型配置：**

```python
root_agent = Agent(
    model='gemini-2.5-flash',
    name='memory_agent',
    after_agent_callback=my_after_agent_callback,
    tools=[load_memory_tool, preload_memory_tool],
)
```

---

## 九、State Delta 机制

**State 类提供 Delta 跟踪：**

```python
class State:
    def __init__(self, value: dict[str, Any], delta: dict[str, Any]):
        self._value = value    # 当前值（从存储加载）
        self._delta = delta    # 待提交的变化

    def __getitem__(self, key):
        if key in self._delta:
            return self._delta[key]
        return self._value[key]

    def __setitem__(self, key, value):
        self._value[key] = value
        self._delta[key] = value  # 同时更新 delta

    def has_delta(self) -> bool:
        return bool(self._delta)
```

**Delta 持久化流程：**

1. Agent 执行时，所有对 `ctx.state[]` 的写入记录在 `EventActions.state_delta`
2. `append_event()` 时，从 `state_delta` 中分离 `temp:` 前缀状态
3. 非 temp 状态持久化到数据库；temp 状态只在内存中生效
4. 下次加载会话时，通过 `_merge_state()` 还原 app/user/session 状态

---

## 十、跨会话记忆检索

**InMemory 实现（关键词匹配）：**
```python
def _extract_words_lower(text: str) -> set[str]:
    return set([word.lower() for word in re.findall(r'[A-Za-z]+', text)])
```

**VertexAI RAG 实现（向量语义）：**
- 上传时：Event JSON 行 → Vertex AI RAG 向量编码
- 检索时：用户查询 → 向量 → 相似度计算 → top-k 结果
- 多用户隔离：解析 source_display_name 检查 app_name + user_id

---

## 十一、代码示例

```python
# 基础 Memory 流程
app = App(
    name="my_app",
    agent=root_agent,
    session_service=InMemorySessionService(),
    memory_service=InMemoryMemoryService(),
)

# 状态 Delta 使用
async def my_tool(ctx: Context) -> str:
    current_count = ctx.state.get("counter", 0)
    ctx.state["counter"] = current_count + 1   # 自动记录在 Delta 中
    ctx.state["temp:cache_key"] = "temp_value"  # 不会持久化
    return f"Counter: {current_count}"

# 分层状态管理
session = await session_service.create_session(
    app_name="my_app", user_id="user123",
    state={
        "app:version": "1.0",       # 应用级
        "user:settings": {...},     # 用户级
        "session_key": "value",     # 会话级
        "temp:cache": {...},        # 临时
    }
)

# Vertex AI RAG
memory_service = VertexAiRagMemoryService(
    rag_corpus="projects/my-project/locations/us-central1/ragCorpora/my-corpus",
    similarity_top_k=5,
    vector_distance_threshold=0.8,
)
```

---

## 十二、优缺点分析

**优势：**
1. **多层架构设计**：清晰分离短期（Session）和长期（MemoryService）记忆
2. **灵活的存储后端**：InMemory → VertexAI RAG → Memory Bank 平滑升级
3. **事件驱动模型**：天然支持完整交互历史记录，便于重放和审计
4. **多用户隔离**：内置 app_name + user_id 隔离，支持多租户
5. **State Delta 机制**：智能跟踪状态变化，app/user/session/temp 四级作用域
6. **即插即用工具**：`LoadMemoryTool` + `PreloadMemoryTool` 双轨记忆注入

**劣势：**
1. **InMemory 精度低**：关键词匹配无法理解语义，不支持模糊匹配
2. **RAG 实现复杂**：upload 格式硬编码，source_display_name 编码方式不够优雅
3. **缺乏自动清理**：无默认 TTL 策略，Memory Bank 的 consolidation 需显式配置
4. **搜索结果排名**：无评分机制，RAG 向量距离阈值需手调
5. **隐私依赖应用层**：完全依赖应用层的 app_name + user_id 过滤检查
