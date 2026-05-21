# OpenAI Agents SDK Memory 深度源码分析

**分析目标**：openai-agents-python（OpenAI Agents SDK）  
**源码路径**：`reference_projects/openai-agents-python/src/agents/`  
**分析日期**：2026-05-12

---

## 1. 框架定位与 Memory 设计哲学

### 1.1 整体定位

OpenAI Agents SDK 是 OpenAI 官方提供的 Agent 编排框架，与 LangChain 等第三方框架不同，它可以深度利用 OpenAI 平台的服务端能力。这一特点直接决定了其 Memory 设计哲学：**优先委托给服务端，客户端仅做最小必要管理**。

### 1.2 三层 Memory 策略

SDK 设计了三种截然不同的记忆管理模式，分层递进：

| 层次 | 机制 | 范围 | 适用场景 |
|------|------|------|----------|
| 第一层 | `generated_items` / `new_items` | 单次 `Runner.run()` 调用内 | 会话内多轮迭代 |
| 第二层 | `Session`（SQLite / Conversations API）| 跨次 `Runner.run()` 调用 | 多轮对话持久化 |
| 第三层 | `conversation_id` / `previous_response_id` | OpenAI 服务端存储 | 全托管会话状态 |

### 1.3 设计哲学：显式优于隐式，服务端优于客户端

SDK 选择了以下核心原则：

1. **框架本身不内置长期记忆**：没有向量数据库、语义检索等高级记忆能力，这是有意为之的设计决策——框架专注 Agent 编排，记忆扩展交给用户或生态插件。
2. **客户端历史是一等公民**：会话历史以结构化 `RunItem` 列表形式在内存中精确管理，每条记录都是可序列化、可重放的。
3. **服务端状态是可选加速器**：通过 `conversation_id` 或 `previous_response_id` 可以把历史管理完全委托给 OpenAI 服务端，减少客户端带宽开销。
4. **Session 协议是扩展点**：通过协议（Protocol）而非抽象类约束 Session 接口，允许用户替换存储后端（SQLite、云数据库等）。

---

## 2. 短期记忆（会话内历史）管理：generated_items / RunItem 列表

### 2.1 RunItem 数据结构层次

`items.py` 中定义了完整的 RunItem 类型体系，所有 RunItem 都继承自 `RunItemBase`：

```python
# src/agents/items.py（第 90-153 行）
@dataclass
class RunItemBase(Generic[T], abc.ABC):
    agent: Agent[Any]
    """The agent whose run caused this item to be generated."""

    raw_item: T
    """The raw Responses item from the run. This will always be either an output item (i.e.
    `openai.types.responses.ResponseOutputItem` or an input item
    (i.e. `openai.types.responses.ResponseInputItemParam`).
    """

    def to_input_item(self) -> TResponseInputItem:
        """Converts this item into an input item suitable for passing to the model."""
        if isinstance(self.raw_item, dict):
            return self.raw_item
        elif isinstance(self.raw_item, BaseModel):
            return self.raw_item.model_dump(exclude_unset=True)
```

### 2.2 完整的 RunItem 类型联合

```python
# src/agents/items.py（第 632-647 行）
RunItem: TypeAlias = (
    MessageOutputItem       # LLM 输出的文本消息
    | ToolSearchCallItem    # 工具搜索请求
    | ToolSearchOutputItem  # 工具搜索结果
    | HandoffCallItem       # 触发 handoff 的工具调用
    | HandoffOutputItem     # handoff 完成后的结果
    | ToolCallItem          # 一般工具调用（函数/计算机/MCP）
    | ToolCallOutputItem    # 工具调用的返回结果
    | ReasoningItem         # 推理链（o3/o1 等推理模型）
    | MCPListToolsItem      # MCP 工具列表查询
    | MCPApprovalRequestItem # MCP 审批请求
    | MCPApprovalResponseItem # MCP 审批响应
    | CompactionItem        # 历史压缩后的摘要条目
    | ToolApprovalItem      # 需要人工审批的工具调用
)
```

### 2.3 RunResult 中的历史维度

每次 `Runner.run()` 调用返回 `RunResult`，其核心字段如下：

```python
# src/agents/result.py（第 175-206 行）
@dataclass
class RunResultBase(abc.ABC):
    input: str | list[TResponseInputItem]
    """原始输入，即 run() 被调用前的条目。"""

    new_items: list[RunItem]
    """本次 Agent 运行过程中新生成的所有条目，包括消息、工具调用及其输出等。"""

    raw_responses: list[ModelResponse]
    """本次运行中模型产生的原始响应列表。"""

    final_output: Any
    """最后一个 Agent 的输出。"""
```

### 2.4 内存中的弱引用优化

SDK 特别设计了弱引用机制来避免 Agent 和 RunItem 之间的循环引用：

```python
# src/agents/items.py（第 101-125 行）
_agent_ref: weakref.ReferenceType[Agent[Any]] | None = field(
    init=False,
    repr=False,
    default=None,
)

def release_agent(self) -> None:
    """Release the strong reference to the agent while keeping a weak reference."""
    if "agent" not in self.__dict__:
        return
    agent = self.__dict__["agent"]
    if agent is None:
        return
    self._agent_ref = weakref.ref(agent) if agent is not None else None
    # Set to None instead of deleting so dataclass repr/asdict keep working.
    self.__dict__["agent"] = None
```

---

## 3. run_items_to_input_items 转换机制

### 3.1 核心转换函数

`run_internal/items.py` 中的 `run_items_to_input_items` 是历史管理的核心引擎：

```python
# src/agents/run_internal/items.py（第 66-95 行）
def run_item_to_input_item(
    run_item: RunItem,
    reasoning_item_id_policy: ReasoningItemIdPolicy | None = None,
) -> TResponseInputItem | None:
    """Convert a run item to model input, optionally stripping reasoning IDs."""
    if run_item.type == "tool_approval_item":
        return None  # 审批条目永远不回传给模型
    to_input = getattr(run_item, "to_input_item", None)
    input_item = to_input() if callable(to_input) else cast(TResponseInputItem, run_item.raw_item)
    if isinstance(input_item, dict) and input_item.get("status") is None:
        input_item = {k: v for k, v in input_item.items() if k != "status"}
    if (
        _should_omit_reasoning_item_ids(reasoning_item_id_policy)
        and run_item.type == "reasoning_item"
    ):
        return _without_reasoning_item_id(input_item)
    return cast(TResponseInputItem, input_item)


def run_items_to_input_items(
    run_items: Sequence[RunItem],
    reasoning_item_id_policy: ReasoningItemIdPolicy | None = None,
) -> list[TResponseInputItem]:
    """Convert run items to model input items while skipping approvals."""
    converted: list[TResponseInputItem] = []
    for run_item in run_items:
        item = run_item_to_input_item(run_item, reasoning_item_id_policy)
        if item is not None:
            converted.append(item)
    return converted
```

### 3.2 孤立工具调用的清理

为防止重试/恢复时重放不完整的工具调用（只有调用没有结果），SDK 实现了孤立清理：

```python
# src/agents/run_internal/items.py（第 98-137 行）
def drop_orphan_function_calls(
    items: list[TResponseInputItem],
    *,
    pruning_indexes: set[int] | None = None,
) -> list[TResponseInputItem]:
    """
    Remove tool call items that do not have corresponding outputs so resumptions or retries do not
    replay stale tool calls.
    """
    completed_call_ids = _completed_call_ids_by_type(items)
    # ...按 call_id 匹配，删除没有对应 output 的 tool call
```

### 3.3 历史去重机制

为解决重试/Handoff 等场景中历史条目重复的问题：

```python
# src/agents/run_internal/items.py（第 282-303 行）
def deduplicate_input_items(items: Sequence[TResponseInputItem]) -> list[TResponseInputItem]:
    """Remove duplicate items that share stable identifiers to avoid re-sending tool outputs."""
    seen_keys: set[str] = set()
    deduplicated: list[TResponseInputItem] = []
    for item in items:
        dedupe_key = _dedupe_key(item)
        if dedupe_key is None:
            deduplicated.append(item)
            continue
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        deduplicated.append(item)
    return deduplicated


def deduplicate_input_items_preferring_latest(
    items: Sequence[TResponseInputItem],
) -> list[TResponseInputItem]:
    """Deduplicate by stable identifiers while keeping the latest occurrence."""
    # deduplicate_input_items keeps the first item per dedupe key. Reverse twice so that
    # the latest item in the original order wins for duplicate IDs/call_ids.
    return list(reversed(deduplicate_input_items(list(reversed(items)))))
```

### 3.4 to_input_list 完整调用链

`RunResult.to_input_list()` 是用户将结果转换为下一轮输入的主要 API：

```python
# src/agents/result.py（第 286-305 行）
def to_input_list(
    self,
    *,
    mode: ToInputListMode = "preserve_all",
) -> list[TResponseInputItem]:
    """Create an input-item view of this run."""
    original_items: list[TResponseInputItem] = ItemHelpers.input_to_new_input_list(self.input)
    reasoning_item_id_policy = getattr(self, "_reasoning_item_id_policy", None)
    replay_items = _input_items_for_result(
        self,
        mode=mode,
        reasoning_item_id_policy=reasoning_item_id_policy,
    )
    return original_items + replay_items
```

调用链：`to_input_list()` → `_input_items_for_result()` → `run_items_to_input_items()` → `run_item_to_input_item()` → `item.to_input_item()`

---

## 4. context 参数设计：用户自定义上下文的传递机制

### 4.1 RunContextWrapper 的角色

`context` 参数不是传递给 LLM 的，而是传递给开发者代码（工具函数、钩子、回调等）的依赖注入容器：

```python
# src/agents/run_context.py（第 43-63 行）
@dataclass(eq=False)
class RunContextWrapper(Generic[TContext]):
    """This wraps the context object that you passed to `Runner.run()`. It also contains
    information about the usage of the agent run so far.

    NOTE: Contexts are not passed to the LLM. They're a way to pass dependencies and data to code
    you implement, like tool functions, callbacks, hooks, etc.
    """

    context: TContext
    """The context object (or None), passed by you to `Runner.run()`"""

    usage: Usage = field(default_factory=Usage)
    """The usage of the agent run so far."""

    turn_input: list[TResponseInputItem] = field(default_factory=list)
    _approvals: dict[str, _ApprovalRecord] = field(default_factory=dict)
    tool_input: Any | None = None
    """Structured input for the current agent tool run, when available."""
```

### 4.2 Context 的 Fork 机制

当 Agent 以工具形式调用（`Agent.as_tool()`）时，框架会 fork 一个子 context，共享审批状态和 usage 统计：

```python
# src/agents/run_context.py（第 457-470 行）
def _fork_with_tool_input(self, tool_input: Any) -> RunContextWrapper[TContext]:
    """Create a child context that shares approvals and usage with tool input set."""
    fork = RunContextWrapper(context=self.context)
    fork.usage = self.usage          # 共享 usage 计数
    fork._approvals = self._approvals  # 共享审批状态
    fork.turn_input = self.turn_input
    fork.tool_input = tool_input
    return fork
```

### 4.3 工具函数中访问 context

工具函数通过 `RunContext` 类型注解自动注入：

```python
# 典型用法（来自 SDK 文档模式）
@function_tool
def my_tool(ctx: RunContext[MyContext], param: str) -> str:
    db = ctx.context.database  # 访问用户注入的依赖
    return db.query(param)
```

---

## 5. conversation_id 服务端记忆：OpenAI 服务端会话状态

### 5.1 三种服务端记忆模式

`Runner.run()` 支持三种方式利用 OpenAI 服务端存储会话状态：

```python
# src/agents/run.py（第 206-254 行）
async def run(
    cls,
    starting_agent: Agent[TContext],
    input: str | list[TResponseInputItem] | RunState[TContext],
    *,
    # ...
    previous_response_id: str | None = None,
    """上一次调用的 response ID，用于服务端延续（Responses API only）"""

    auto_previous_response_id: bool = False,
    """自动从上一个 response 中提取 ID，用于延续"""

    conversation_id: str | None = None,
    """OpenAI Conversations API 的会话 ID，全托管模式"""
    # ...
```

**区别说明**：
- `conversation_id`：使用 OpenAI Conversations API，服务端完全管理历史，每次调用只发送增量
- `previous_response_id`：使用 Responses API 的延续功能，服务端按 response_id 拼接历史
- `auto_previous_response_id`：自动从上一次结果中提取 response_id 继续延续

### 5.2 OpenAIServerConversationTracker 实现细节

```python
# src/agents/run_internal/oai_conversation.py（第 98-135 行）
@dataclass
class OpenAIServerConversationTracker:
    """Track server-side conversation state for conversation-aware runs.

    This tracker keeps three complementary views of what has already been acknowledged:

    - Object identity for prepared items in the current Python process.
    - Stable server item IDs and tool call IDs returned by the provider.
    - Content fingerprints for retry/resume paths where object identity changes.
    """

    conversation_id: str | None = None
    previous_response_id: str | None = None
    auto_previous_response_id: bool = False

    # In-process object identity for items that have already been delivered.
    sent_items: set[int] = field(default_factory=set)
    server_items: set[int] = field(default_factory=set)

    # Stable provider identifiers returned by the Responses API.
    server_item_ids: set[str] = field(default_factory=set)
    server_tool_call_ids: set[str] = field(default_factory=set)
    server_output_fingerprints: set[str] = field(default_factory=set)

    # Content-based dedupe for resume/retry paths where objects are reconstructed.
    sent_item_fingerprints: set[str] = field(default_factory=set)
```

### 5.3 OpenAIConversationsSession 实现

```python
# src/agents/memory/openai_conversations_session.py（第 23-126 行）
class OpenAIConversationsSession(SessionABC):
    """使用 OpenAI Conversations API 在服务端持久化会话历史。"""

    async def get_items(self, limit: int | None = None) -> list[TResponseInputItem]:
        session_id = await self._get_session_id()
        all_items = []
        async for item in self._openai_client.conversations.items.list(
            conversation_id=session_id,
            order="asc",
        ):
            all_items.append(item.model_dump(exclude_unset=True))
        return all_items

    async def add_items(self, items: list[TResponseInputItem]) -> None:
        session_id = await self._get_session_id()
        await self._openai_client.conversations.items.create(
            conversation_id=session_id,
            items=items,
        )
```

---

## 6. 跨 Agent Handoff 中的状态传递

### 6.1 HandoffInputData 数据结构

Handoff 时历史传递通过 `HandoffInputData` 精确控制：

```python
# src/agents/handoffs/__init__.py（第 43-83 行）
@dataclass(frozen=True)
class HandoffInputData:
    input_history: str | tuple[TResponseInputItem, ...]
    """The input history before Runner.run() was called."""

    pre_handoff_items: tuple[RunItem, ...]
    """The items generated before the agent turn where the handoff was invoked."""

    new_items: tuple[RunItem, ...]
    """The new items generated during the current agent turn, including the item that triggered
    the handoff and the tool output message representing the response from the handoff output.
    """

    run_context: RunContextWrapper[Any] | None = None

    input_items: tuple[RunItem, ...] | None = None
    """
    Items to include in the next agent's input. When set, these items are used instead of
    new_items for building the input to the next agent. This allows filtering duplicates
    from agent input while preserving all items in new_items for session history.
    """
```

### 6.2 Handoff 的 input_filter 机制

每个 Handoff 都可以附带一个 `input_filter` 函数来精确控制传递给下一个 Agent 的历史：

```python
# src/agents/handoffs/__init__.py（第 126-140 行）
@dataclass
class Handoff(Generic[TContext, TAgent]):
    input_filter: HandoffInputFilter | None = None
    """A function that filters the inputs that are passed to the next agent.

    By default, the new agent sees the entire conversation history. In some cases, you may want to
    filter inputs (for example, to remove older inputs or remove tools from existing inputs). The
    function receives the entire conversation history so far, including the input item that
    triggered the handoff and a tool call output item representing the handoff tool's output. You
    are free to modify the input history or new items as you see fit. The next agent receives the
    input history plus `input_items` when provided, otherwise it receives `new_items`. Use
    `input_items` to filter model input while keeping `new_items` intact for session history.
    """

    nest_handoff_history: bool | None = None
    """Override the run-level `nest_handoff_history` behavior for this handoff only."""
```

### 6.3 nest_handoff_history 功能

RunConfig 提供了一个 beta 特性，可以将 Handoff 前的历史折叠为单条 assistant 消息：

```python
# src/agents/run_config.py（第 183-189 行）
nest_handoff_history: bool = False
"""Opt-in beta: wrap prior run history in a single assistant message before handing off when no
custom input filter is set. This is disabled by default while we stabilize nested handoffs; set
to True to enable the collapsed transcript behavior. Server-managed conversations
(`conversation_id`, `previous_response_id`, or `auto_previous_response_id`) automatically
disable this behavior with a warning.
"""
```

### 6.4 HandoffOutputItem 的双 Agent 引用

```python
# src/agents/items.py（第 276-330 行）
@dataclass
class HandoffOutputItem(RunItemBase[TResponseInputItem]):
    """Represents the output of a handoff."""

    raw_item: TResponseInputItem

    source_agent: Agent[Any]
    """The agent that made the handoff."""

    target_agent: Agent[Any]
    """The agent that is being handed off to."""

    type: Literal["handoff_output_item"] = "handoff_output_item"
```

---

## 7. 长期记忆缺失分析：为什么 SDK 不内置长期记忆

### 7.1 官方明确的设计边界

通过源码分析，SDK 明确只提供三类存储：
- **SQLiteSession**：本地文件持久化，适合开发/单机场景
- **OpenAIConversationsSession**：OpenAI 平台托管，适合云原生场景
- **OpenAIResponsesCompactionSession**：历史压缩包装，解决上下文窗口限制

完全**没有**：向量数据库集成、语义搜索、摘要生成、跨会话检索等长期记忆能力。

### 7.2 设计决策分析

**不内置长期记忆的理由**：

1. **职责分离**：SDK 定位为 Agent 编排框架，而非记忆管理框架。记忆是应用层关切，不是框架层关切。
2. **生态多样性**：不同应用需要不同的长期记忆后端（Pinecone、Weaviate、pgvector 等），强行内置会带来不必要的依赖。
3. **扩展点已预留**：`Session` 协议允许用户实现任意存储后端，包括结合向量数据库的高级检索 session。
4. **OpenAI 平台能力委托**：通过 `conversation_id`，OpenAI 平台本身可以提供服务端级别的持久化；OpenAI Memory API（独立产品）提供长期记忆，无需在 SDK 层重复实现。

### 7.3 上下文压缩作为折中方案

SDK 提供了 `OpenAIResponsesCompactionSession` 作为应对上下文长度限制的折中方案：

```python
# src/agents/memory/openai_responses_compaction_session.py（第 54-75 行）
DEFAULT_COMPACTION_THRESHOLD = 10

def default_should_trigger_compaction(context: dict[str, Any]) -> bool:
    """Default decision: compact when >= 10 candidate items exist."""
    return len(context["compaction_candidate_items"]) >= DEFAULT_COMPACTION_THRESHOLD
```

当会话历史积累到一定量（默认 10 条非用户消息）时，自动调用 `responses.compact` API 生成摘要，替换原历史。这是服务端摘要，不是语义检索型长期记忆。

---

## 8. max_turns 与历史管理

### 8.1 默认值与定义

```python
# src/agents/run_config.py（第 33 行）
DEFAULT_MAX_TURNS = 10
```

```python
# src/agents/run.py（第 237-241 行）
max_turns: The maximum number of turns to run the agent for. A turn is
    defined as one AI invocation (including any tool calls that might occur).
    Pass `None` to disable the turn limit.
```

**重要**：`max_turns` 计数的是"AI 调用次数"（即 `responses.create` 调用次数），而不是用户消息数量。一次用户问题可能触发多轮 AI 调用（工具调用后再次调用 AI）。

### 8.2 max_turns 与历史无直接关系

`max_turns` 限制的是**执行轮数**，不直接截断历史。历史长度由以下因素决定：
- Session 的 `limit` 参数（最近 N 条）
- `call_model_input_filter` 回调（自定义截断逻辑）
- `OpenAIResponsesCompactionSession`（自动压缩摘要）

### 8.3 MaxTurnsExceeded 与 RunErrorHandlers

超出 `max_turns` 时，SDK 抛出 `MaxTurnsExceeded` 异常，但允许通过 `error_handlers` 优雅处理：

```python
# RunResultStreaming._check_errors（result.py 第 793-800 行）
if (
    self.max_turns is not None
    and self.current_turn > self.max_turns
    and not self._max_turns_handled
):
    max_turns_exc = MaxTurnsExceeded(f"Max turns ({self.max_turns}) exceeded")
    max_turns_exc.run_data = self._create_error_details()
    self._stored_exception = max_turns_exc
```

---

## 9. Session 接口设计与 prepare_input_with_session 核心流程

### 9.1 Session 协议定义

```python
# src/agents/memory/session.py（第 13-54 行）
@runtime_checkable
class Session(Protocol):
    """Protocol for session implementations."""

    session_id: str
    session_settings: SessionSettings | None = None

    async def get_items(self, limit: int | None = None) -> list[TResponseInputItem]:
        """Retrieve the conversation history for this session."""
        ...

    async def add_items(self, items: list[TResponseInputItem]) -> None:
        """Add new items to the conversation history."""
        ...

    async def pop_item(self) -> TResponseInputItem | None:
        """Remove and return the most recent item from the session."""
        ...

    async def clear_session(self) -> None:
        """Clear all items for this session."""
        ...
```

### 9.2 prepare_input_with_session 整合流程

这是 Session 与运行时历史对接的核心函数：

```python
# src/agents/run_internal/session_persistence.py（第 54-187 行）
async def prepare_input_with_session(
    input: str | list[TResponseInputItem],
    session: Session | None,
    session_input_callback: SessionInputCallback | None,
    session_settings: SessionSettings | None = None,
    *,
    include_history_in_prepared_input: bool = True,
    preserve_dropped_new_items: bool = False,
) -> tuple[str | list[TResponseInputItem], list[TResponseInputItem]]:
    """Prepare model input from session history plus the new turn input.

    Returns a tuple of:
    1. The prepared input to send to the model (history + new input, normalized and deduped).
    2. The subset of items to append to the session store for this turn.
    """
    if session is None:
        return input, []

    history = await session.get_items()
    new_input_list = [ensure_input_item_format(item) for item in ItemHelpers.input_to_new_input_list(input)]

    # 如果有 session_input_callback，交给用户定制合并逻辑
    if session_input_callback is None:
        prepared_items_raw = converted_history + new_input_list
        appended_items = list(new_input_list)
    else:
        combined = session_input_callback(history_for_callback, new_items_for_callback)
        # ... 精确比对哪些是新增条目

    # 最终规范化和去重
    filtered = drop_orphan_function_calls(prepared_as_inputs, ...)
    normalized = normalize_input_items_for_api(filtered)
    deduplicated = deduplicate_input_items_preferring_latest(normalized)

    return deduplicated, normalize_input_items_for_api(appended_as_inputs)
```

### 9.3 SessionInputCallback 定制

用户可以通过 `SessionInputCallback` 定制历史合并逻辑（例如只保留最近 5 条历史）：

```python
# src/agents/memory/util.py
SessionInputCallback = Callable[
    [list[TResponseInputItem], list[TResponseInputItem]],
    MaybeAwaitable[list[TResponseInputItem]],
]
"""
Args:
    history_items: The list of items from the session history.
    new_items: The list of new input items for the current turn.

Returns:
    A list of combined items to be used as input for the agent.
"""
```

---

## 10. 与其他框架的对比

### 10.1 核心设计理念对比

| 特性 | OpenAI Agents SDK | LangChain | LangGraph |
|------|------------------|-----------|-----------|
| 短期记忆 | RunItem 列表（in-memory，结构化） | ConversationBufferMemory | State Graph 节点状态 |
| 持久化方式 | Session 协议（SQLite/Conversations API） | 多种 Memory 实现（Redis/文件等） | Checkpointer（多种后端） |
| 长期记忆 | 不内置（用户扩展） | VectorStoreRetrieverMemory | 外部检索工具 |
| 历史格式 | TResponseInputItem（OpenAI Responses API 格式） | BaseMessage 列表 | 自定义 TypedDict |
| 服务端集成 | 深度集成（conversation_id、Responses API） | 无原生服务端集成 | 无原生服务端集成 |
| 上下文压缩 | OpenAIResponsesCompactionSession（LLM 摘要）| ConversationSummaryMemory | 可通过自定义节点实现 |
| 历史过滤 | Handoff input_filter（精确控制 Handoff 时传递的历史） | 需手动处理 | Subgraph 边可过滤 |

### 10.2 OpenAI Agents SDK 的独特之处

1. **双层历史模型**：区分"模型输入历史"（`_model_input_items`）和"会话完整历史"（`new_items`/`_session_items`），Handoff 时的过滤不影响 Session 存储的完整性。
2. **内容指纹去重**（`fingerprint_input_item`）：通过内容哈希实现跨重试/恢复的精确去重，避免服务端和客户端历史重复。
3. **弱引用内存管理**：RunItem 持有 Agent 的弱引用，`release_agents()` 可以主动释放 Agent 图，仅保留历史数据。
4. **服务端状态追踪**（`OpenAIServerConversationTracker`）：专门为 OpenAI Responses API 设计，精确追踪哪些条目已经被服务端确认，实现增量传输。

---

## 11. 代码示例：典型使用模式

### 示例 1：基础多轮对话（手动历史管理）

```python
# 最基础的历史传递：result.to_input_list() 作为下一轮输入
result1 = await Runner.run(agent, "你好，我叫张三")
result2 = await Runner.run(agent, result1.to_input_list() + [{"role": "user", "content": "我的名字是什么？"}])
```

### 示例 2：SQLiteSession 自动历史管理

```python
from agents.memory import SQLiteSession

session = SQLiteSession("user_001", db_path="./conversations.db")

# 每次调用自动从 session 读取历史，运行后自动写入
result1 = await Runner.run(agent, "你好，我叫张三", session=session)
result2 = await Runner.run(agent, "我的名字是什么？", session=session)
# session 自动拼接历史，无需手动 to_input_list()
```

### 示例 3：conversation_id 全托管模式

```python
# 使用 OpenAI 服务端全托管会话历史
result1 = await Runner.run(agent, "你好，我叫张三", conversation_id="conv_abc123")
result2 = await Runner.run(agent, "我的名字是什么？", conversation_id="conv_abc123")
# 服务端自动管理历史，客户端每次只发送新增内容
```

### 示例 4：历史压缩 Session

```python
from agents.memory import SQLiteSession
from agents.memory.openai_responses_compaction_session import OpenAIResponsesCompactionSession

underlying = SQLiteSession("user_001")
session = OpenAIResponsesCompactionSession(
    session_id="user_001",
    underlying_session=underlying,
    model="gpt-4.1",
    should_trigger_compaction=lambda ctx: len(ctx["compaction_candidate_items"]) >= 20,
)

# 当非用户消息积累到 20 条时，自动调用 responses.compact 压缩历史
result = await Runner.run(agent, "帮我分析这份报告...", session=session)
```

### 示例 5：Handoff 历史过滤

```python
from agents.handoffs import handoff, HandoffInputData

def filter_for_specialist(data: HandoffInputData) -> HandoffInputData:
    """只传递最近 3 轮对话给专家 Agent"""
    recent_items = data.new_items[-6:]  # 最近 3 轮（调用+结果各1条）
    return data.clone(new_items=recent_items)

handoff_to_specialist = handoff(
    specialist_agent,
    input_filter=filter_for_specialist,
)
```

### 示例 6：自定义 SessionInputCallback 截断历史

```python
from agents import RunConfig

def keep_last_5_turns(history: list, new_input: list) -> list:
    """只保留最近 5 轮历史 + 当前新输入"""
    return history[-10:] + new_input  # 每轮 2 条（用户+助手），5 轮 = 10 条

result = await Runner.run(
    agent,
    "继续讨论...",
    session=session,
    run_config=RunConfig(session_input_callback=keep_last_5_turns),
)
```

---

## 12. 优缺点分析

### 12.1 优点

**架构优势**：
1. **精确的历史类型系统**：`RunItem` 联合类型精确建模了 Agent 运行的每种事件，远比 LangChain 的 `BaseMessage` 字符串列表更结构化。
2. **服务端能力深度集成**：`conversation_id` 和 `previous_response_id` 充分利用 OpenAI Responses API 的服务端存储，减少重复传输带宽。
3. **增量传输优化**：`OpenAIServerConversationTracker` 通过内容指纹精确追踪哪些内容已传输，避免重复发送。
4. **Session 协议可扩展**：`@runtime_checkable` 的 Protocol 设计允许无侵入式地替换存储后端。
5. **Handoff 历史隔离**：`input_items` 字段允许 Handoff 时过滤模型输入，同时保持 Session 历史完整性。
6. **弱引用内存优化**：RunItem 和 Agent 之间的弱引用设计，支持在保留历史的同时释放 Agent 对象。

**生产实用性**：
1. **自动上下文压缩**：`OpenAIResponsesCompactionSession` 解决了长对话的 token 限制问题。
2. **回滚机制**：Session 的 `pop_item` + `rewind_session_items` 实现了会话项目的精确回滚。
3. **并发安全**：SQLiteSession 实现了线程安全的文件锁机制。

### 12.2 缺点

**功能局限**：
1. **无原生长期记忆**：没有向量数据库集成，跨会话的语义检索需要用户自行实现。
2. **无摘要生成策略**：`OpenAIResponsesCompactionSession` 依赖 OpenAI 的 `responses.compact` API，不支持自定义摘要模型或本地运行。
3. **OpenAI 平台绑定**：`conversation_id`、`previous_response_id`、`OpenAIResponsesCompactionSession` 等高级功能只适用于 OpenAI 模型；其他 provider 无法受益。
4. **Session 无分片设计**：`get_items(limit=N)` 只支持取最近 N 条，无法按时间段、话题等维度检索。

**工程复杂性**：
1. **双历史视图增加理解成本**：`_model_input_items` 与 `new_items`/`_session_items` 分离的设计虽然功能强大，但对框架使用者理解门槛较高。
2. **多种记忆机制可能冲突**：`session`、`conversation_id`、`previous_response_id` 三者不能同时使用，SDK 内部有 `validate_session_conversation_settings` 检查，但用户容易混淆。
3. **CompactionSession 的不透明性**：压缩后历史被替换，一旦压缩出错，历史不可恢复（虽然有备份还原逻辑）。

---

## 总结

OpenAI Agents SDK 的 Memory 设计体现了"专注编排、信任平台"的哲学。框架将会话内历史以精确的 `RunItem` 类型列表管理，通过 `Session` 协议实现客户端持久化，通过 `conversation_id`/`previous_response_id` 利用 OpenAI 服务端能力，并以 `OpenAIResponsesCompactionSession` 解决上下文长度限制。长期记忆则显式地留给用户和生态扩展，保持框架职责清晰。

对于 **MyReactAgent Phase 3** 的长短期记忆实现，可以借鉴以下设计：
1. **Session 协议化**：通过 Protocol/ABC 定义存储接口，允许多种后端（内存、SQLite、向量数据库）
2. **RunItem 类型化**：将历史条目强类型化，而非简单字符串列表
3. **增量传输优化**：追踪已发送内容，避免重复传输
4. **历史过滤钩子**：在 Handoff 和 Agent 调用时提供历史过滤扩展点
5. **上下文压缩策略**：提供基于 LLM 的历史摘要，作为 Phase 4 的可选功能
