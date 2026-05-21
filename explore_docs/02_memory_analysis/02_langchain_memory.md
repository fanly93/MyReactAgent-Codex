# LangChain Memory 系统深度源码分析

## 1. Memory 系统架构概述

LangChain 的 Memory 系统是为了在对话链中维持状态而设计的一套抽象和实现。整体设计思路遵循以下原则：

### 1.1 核心设计目标

- **有状态性**：使 Chain 能够记住过去的交互信息
- **灵活性**：支持多种存储和检索策略
- **可组合性**：允许不同的 Memory 实现组合使用
- **异步支持**：提供同步和异步 API

### 1.2 分层结构

```
┌─────────────────────────────────────────┐
│      Chain / Agent (使用方)              │
├─────────────────────────────────────────┤
│  Memory Interface                       │
│  ├─ load_memory_variables()  (加载)    │
│  ├─ save_context()           (保存)    │
│  └─ memory_variables property (变量名) │
├─────────────────────────────────────────┤
│  Memory Implementations                 │
│  ├─ ConversationBufferMemory            │
│  ├─ ConversationSummaryMemory           │
│  ├─ ConversationTokenBufferMemory       │
│  ├─ VectorStoreRetrieverMemory          │
│  └─ ...                                 │
├─────────────────────────────────────────┤
│  Chat Message History (消息存储层)      │
│  ├─ InMemoryChatMessageHistory          │
│  ├─ RedisC✓ChatMessageHistory           │
│  └─ Other Persistent Stores             │
└─────────────────────────────────────────┘
```

### 1.3 数据流

Chain 执行时的 Memory 交互流程：

```
Chain.invoke(input_dict)
    ↓
prep_inputs()
    ├─ memory.load_memory_variables(inputs)  // 获取历史记录
    └─ 合并输入和历史记录
    ↓
_call(inputs)  // 执行实际逻辑
    ↓
prep_outputs()
    ├─ 验证输出
    ├─ memory.save_context(inputs, outputs)  // 保存当前交互
    └─ 返回最终输出
```

---

## 2. 核心抽象接口

### 2.1 BaseMemory - 最基础的抽象

**位置**：`langchain_classic/base_memory.py`

```python
@deprecated(
    since="0.3.3",
    removal="2.0.0",
    alternative="langchain.agents.create_agent",
)
class BaseMemory(Serializable, ABC):
    """Abstract base class for memory in Chains.
    
    Memory refers to state in Chains. Memory can be used to store information about
    past executions of a Chain and inject that information into the inputs of
    future executions of the Chain.
    """
```

**关键方法**：

| 方法 | 签名 | 说明 |
|------|------|------|
| `memory_variables` | `@property -> list[str]` | 返回该 Memory 提供的变量名列表 |
| `load_memory_variables()` | `(inputs: dict) -> dict[str, Any]` | 根据输入加载和返回记忆变量 |
| `aload_memory_variables()` | `async (inputs: dict) -> dict[str, Any]` | 异步版本 |
| `save_context()` | `(inputs: dict, outputs: dict) -> None` | 保存本次交互信息到 Memory |
| `asave_context()` | `async (inputs: dict, outputs: dict) -> None` | 异步版本 |
| `clear()` | `() -> None` | 清空 Memory 内容 |
| `aclear()` | `async () -> None` | 异步版本 |

**关键特性**：
- 使用 Pydantic BaseModel，支持序列化
- 提供了异步执行器 `run_in_executor` 的默认实现
- 所有方法都是抽象方法，需要子类实现

### 2.2 BaseChatMemory - 聊天记忆基类

**位置**：`langchain_classic/memory/chat_memory.py`

```python
@deprecated(
    since="0.3.1",
    removal="2.0.0",
    alternative="langchain.agents.create_agent",
)
class BaseChatMemory(BaseMemory, ABC):
    """Abstract base class for chat memory.

    **ATTENTION** This abstraction was created prior to when chat models had
    native tool calling capabilities. It does **NOT** support native tool 
    calling capabilities for chat models and will fail SILENTLY if used with 
    a chat model that has native tool calling.
    """
    
    chat_memory: BaseChatMessageHistory = Field(
        default_factory=InMemoryChatMessageHistory,
    )
    output_key: str | None = None
    input_key: str | None = None
    return_messages: bool = False
```

**关键属性**：

| 属性 | 类型 | 说明 |
|------|------|------|
| `chat_memory` | `BaseChatMessageHistory` | 消息存储的实际实现 |
| `output_key` | `str \| None` | 从 outputs 中提取哪个字段作为 AI 响应 |
| `input_key` | `str \| None` | 从 inputs 中提取哪个字段作为人类输入 |
| `return_messages` | `bool` | 是否以消息对象列表的形式返回（而不是字符串） |

**核心实现**：

```python
def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context from this conversation to buffer."""
    input_str, output_str = self._get_input_output(inputs, outputs)
    self.chat_memory.add_messages(
        [
            HumanMessage(content=input_str),
            AIMessage(content=output_str),
        ],
    )

def clear(self) -> None:
    """Clear memory contents."""
    self.chat_memory.clear()
```

**关键机制** - `_get_input_output()`：
- 自动推导 `input_key` 和 `output_key`
- 如果没有明确指定，通过排除 memory_variables 来推导输入键
- 处理多输出情况（优先选择"output"键或单一键）

### 2.3 BaseChatMessageHistory - 消息存储接口

**位置**：`langchain_core/chat_history.py`

```python
class BaseChatMessageHistory(ABC):
    """Abstract base class for storing chat message history.
    
    Implementations guidelines:
    - Implementations are expected to override add_messages, aget_messages, 
      clear, aclear for their specific storage backend
    - Default implementations use run_in_executor for async
    """
    
    messages: list[BaseMessage]  # 必须实现的属性
```

**关键方法**：

| 方法 | 说明 |
|------|------|
| `add_message()` | 添加单条消息 |
| `add_messages()` | 批量添加消息（应覆盖以优化性能） |
| `aadd_messages()` | 异步批量添加 |
| `clear()` | 清空所有消息 |
| `aclear()` | 异步清空 |

---

## 3. 内置 Memory 类型清单

### 3.1 ConversationBufferMemory（基础缓冲区）

**位置**：`langchain_classic/memory/buffer.py`

**特点**：最简单的实现，存储完整的对话历史

```python
class ConversationBufferMemory(BaseChatMemory):
    """A basic memory implementation that simply stores the conversation history.
    
    This stores the entire conversation history in memory without any
    additional processing.
    """
    
    human_prefix: str = "Human"
    ai_prefix: str = "AI"
    memory_key: str = "history"
```

**属性与方法**：
- `buffer` 属性：返回格式化后的内存缓冲区（字符串或消息列表）
- `buffer_as_str`：以字符串形式（格式："Human: xxx\nAI: yyy"）
- `buffer_as_messages`：以消息对象列表形式
- `load_memory_variables()`：返回 `{self.memory_key: self.buffer}`

**适用场景**：
- 对话历史不会很长的场景
- 需要完整历史用于上下文的应用

**核心代码示例**：

```python
@property
def buffer(self) -> Any:
    """String buffer of memory."""
    return self.buffer_as_messages if self.return_messages else self.buffer_as_str

@property
def buffer_as_str(self) -> str:
    """Exposes the buffer as a string in case return_messages is False."""
    return get_buffer_string(
        self.chat_memory.messages,
        human_prefix=self.human_prefix,
        ai_prefix=self.ai_prefix,
    )

@override
def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, Any]:
    """Return history buffer."""
    return {self.memory_key: self.buffer}
```

### 3.2 ConversationStringBufferMemory（字符串专用）

**位置**：`langchain_classic/memory/buffer.py`

**特点**：针对纯文本对话优化，不使用消息对象

```python
class ConversationStringBufferMemory(BaseMemory):
    """Equivalent to ConversationBufferMemory but tailored more specifically
    for string-based conversations rather than chat models."""
    
    human_prefix: str = "Human"
    ai_prefix: str = "AI"
    buffer: str = ""
    memory_key: str = "history"

def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context from this conversation to buffer."""
    human = f"{self.human_prefix}: " + inputs[prompt_input_key]
    ai = f"{self.ai_prefix}: " + outputs[output_key]
    self.buffer += f"\n{human}\n{ai}"
```

**区别于 ConversationBufferMemory**：
- 不依赖消息对象，直接操作字符串
- `return_messages` 必须为 False
- 更适合文本生成模型而非聊天模型

### 3.3 ConversationBufferWindowMemory（滑动窗口）

**位置**：`langchain_classic/memory/buffer_window.py`

**特点**：只保留最近的 k 个对话轮次

```python
class ConversationBufferWindowMemory(BaseChatMemory):
    """Use to keep track of the last k turns of a conversation.
    
    If the number of messages in the conversation is more than the maximum number
    of messages to keep, the oldest messages are dropped.
    """
    
    k: int = 5  # 保留的对话轮次数（每轮包含 2 条消息）

@property
def buffer_as_str(self) -> str:
    """Exposes the buffer as a string in case return_messages is False."""
    messages = self.chat_memory.messages[-self.k * 2 :] if self.k > 0 else []
    return get_buffer_string(
        messages,
        human_prefix=self.human_prefix,
        ai_prefix=self.ai_prefix,
    )
```

**适用场景**：
- 对话历史长度有限制的场景
- 需要快速窗口大小的推理（固定上下文）

### 3.4 ConversationTokenBufferMemory（令牌限制）

**位置**：`langchain_classic/memory/token_buffer.py`

**特点**：根据令牌数而非消息数限制历史大小

```python
class ConversationTokenBufferMemory(BaseChatMemory):
    """Conversation chat memory with token limit.
    
    Keeps only the most recent messages in the conversation under the constraint
    that the total number of tokens in the conversation does not exceed a certain limit.
    """
    
    llm: BaseLanguageModel
    max_token_limit: int = 2000

def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context from this conversation to buffer. Pruned."""
    super().save_context(inputs, outputs)
    # Prune buffer if it exceeds max token limit
    buffer = self.chat_memory.messages
    curr_buffer_length = self.llm.get_num_tokens_from_messages(buffer)
    if curr_buffer_length > self.max_token_limit:
        pruned_memory = []
        while curr_buffer_length > self.max_token_limit:
            pruned_memory.append(buffer.pop(0))
            curr_buffer_length = self.llm.get_num_tokens_from_messages(buffer)
```

**适用场景**：
- 严格的上下文窗口限制
- 需要基于实际令牌数而非消息数进行剪枝
- 与具体 LLM 的令牌计算相关联

### 3.5 ConversationSummaryMemory（LLM 摘要）

**位置**：`langchain_classic/memory/summary.py`

**特点**：使用 LLM 持续生成对话摘要

```python
class ConversationSummaryMemory(BaseChatMemory, SummarizerMixin):
    """Continually summarizes the conversation history.
    
    The summary is updated after each conversation turn.
    The implementations returns a summary of the conversation history which
    can be used to provide context to the model.
    """
    
    buffer: str = ""  # 累积摘要
    memory_key: str = "history"

def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context from this conversation to buffer."""
    super().save_context(inputs, outputs)
    self.buffer = self.predict_new_summary(
        self.chat_memory.messages[-2:],  # 只用最新的两条消息
        self.buffer,
    )
```

**SummarizerMixin 提供的核心方法**：

```python
def predict_new_summary(
    self,
    messages: list[BaseMessage],
    existing_summary: str,
) -> str:
    """Predict a new summary based on the messages and existing summary."""
    new_lines = get_buffer_string(
        messages,
        human_prefix=self.human_prefix,
        ai_prefix=self.ai_prefix,
    )
    chain = LLMChain(llm=self.llm, prompt=self.prompt)
    return chain.predict(summary=existing_summary, new_lines=new_lines)
```

**默认 Prompt**（摘要模板）：

```
Progressively summarize the lines of conversation provided, adding onto 
the previous summary returning a new summary.

Current summary:
{summary}

New lines of conversation:
{new_lines}

New summary:
```

**适用场景**：
- 长对话的压缩
- 需要语义理解的摘要
- 计算成本较高但精度要求高

### 3.6 ConversationSummaryBufferMemory（摘要+缓冲组合）

**位置**：`langchain_classic/memory/summary_buffer.py`

**特点**：结合 LLM 摘要和令牌限制，保留最近消息 + 摘要

```python
class ConversationSummaryBufferMemory(BaseChatMemory, SummarizerMixin):
    """Buffer with summarizer for storing conversation memory.
    
    Provides a running summary of the conversation together with the most recent
    messages in the conversation under the constraint that the total number of
    tokens in the conversation does not exceed a certain limit.
    """
    
    max_token_limit: int = 2000
    moving_summary_buffer: str = ""

def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, Any]:
    """Return history buffer."""
    buffer = self.chat_memory.messages
    if self.moving_summary_buffer != "":
        first_messages: list[BaseMessage] = [
            self.summary_message_cls(content=self.moving_summary_buffer),
        ]
        buffer = first_messages + buffer
    if self.return_messages:
        final_buffer: Any = buffer
    else:
        final_buffer = get_buffer_string(buffer, ...)
    return {self.memory_key: final_buffer}

def prune(self) -> None:
    """Prune buffer if it exceeds max token limit."""
    buffer = self.chat_memory.messages
    curr_buffer_length = self.llm.get_num_tokens_from_messages(buffer)
    if curr_buffer_length > self.max_token_limit:
        pruned_memory = []
        while curr_buffer_length > self.max_token_limit:
            pruned_memory.append(buffer.pop(0))
            curr_buffer_length = self.llm.get_num_tokens_from_messages(buffer)
        self.moving_summary_buffer = self.predict_new_summary(
            pruned_memory,
            self.moving_summary_buffer,
        )
```

**工作机制**：
1. 新消息添加到 chat_memory
2. 检查总令牌数是否超过限制
3. 如果超过，取出旧消息，用 LLM 生成摘要
4. 返回时：摘要消息 + 最近的消息

**适用场景**：
- 需要完整近期对话 + 历史摘要的平衡
- 长期对话的高效管理

### 3.7 VectorStoreRetrieverMemory（向量存储检索）

**位置**：`langchain_classic/memory/vectorstore.py`

**特点**：使用向量相似性检索相关历史记录

```python
class VectorStoreRetrieverMemory(BaseMemory):
    """Vector Store Retriever Memory.
    
    Store the conversation history in a vector store and retrieves the relevant
    parts of past conversation based on the input.
    """
    
    retriever: VectorStoreRetriever = Field(exclude=True)
    memory_key: str = "history"
    input_key: str | None = None
    return_docs: bool = False
    exclude_input_keys: Sequence[str] = Field(default_factory=tuple)

def load_memory_variables(
    self,
    inputs: dict[str, Any],
) -> dict[str, list[Document] | str]:
    """Return history buffer."""
    input_key = self._get_prompt_input_key(inputs)
    query = inputs[input_key]
    docs = self.retriever.invoke(query)
    return self._documents_to_memory_variables(docs)

def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context from this conversation to buffer."""
    documents = self._form_documents(inputs, outputs)
    self.retriever.add_documents(documents)

def _form_documents(
    self,
    inputs: dict[str, Any],
    outputs: dict[str, str],
) -> list[Document]:
    """Format context from this conversation to buffer."""
    exclude = set(self.exclude_input_keys)
    exclude.add(self.memory_key)
    filtered_inputs = {k: v for k, v in inputs.items() if k not in exclude}
    texts = [
        f"{k}: {v}"
        for k, v in list(filtered_inputs.items()) + list(outputs.items())
    ]
    page_content = "\n".join(texts)
    return [Document(page_content=page_content)]
```

**工作流程**：
1. **加载**：对新输入进行向量化，通过 retriever 搜索相似的历史消息
2. **保存**：将当前交互转换为 Document，添加到向量存储

**适用场景**：
- 超长对话的语义检索
- 需要相关信息精准匹配的场景
- 支持持久化向量存储（Chroma, Pinecone 等）

### 3.8 ConversationEntityMemory（实体提取与跟踪）

**位置**：`langchain_classic/memory/entity.py`

**特点**：动态提取对话中的实体，并为每个实体维护摘要

```python
class ConversationEntityMemory(BaseChatMemory):
    """Entity extractor & summarizer memory.
    
    Extracts named entities from the recent chat history and generates summaries.
    With a swappable entity store, persisting entities across conversations.
    Defaults to an in-memory entity store, and can be swapped out for a Redis,
    SQLite, or other entity store.
    """
    
    llm: BaseLanguageModel
    entity_extraction_prompt: BasePromptTemplate = ENTITY_EXTRACTION_PROMPT
    entity_summarization_prompt: BasePromptTemplate = ENTITY_SUMMARIZATION_PROMPT
    entity_cache: list[str] = []
    k: int = 3  # 考虑最近的 k 个消息对
    entity_store: BaseEntityStore = Field(default_factory=InMemoryEntityStore)

def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, Any]:
    """Load memory variables."""
    chain = LLMChain(llm=self.llm, prompt=self.entity_extraction_prompt)
    
    # 从最近的 k*2 条消息中提取实体
    buffer_string = get_buffer_string(
        self.buffer[-self.k * 2 :],
        human_prefix=self.human_prefix,
        ai_prefix=self.ai_prefix,
    )
    
    # LLM 提取实体（返回逗号分隔的列表或"NONE"）
    output = chain.predict(
        history=buffer_string,
        input=inputs[prompt_input_key],
    )
    
    if output.strip() == "NONE":
        entities = []
    else:
        entities = [w.strip() for w in output.split(",")]
    
    # 为每个实体获取已存储的摘要
    entity_summaries = {}
    for entity in entities:
        entity_summaries[entity] = self.entity_store.get(entity, "")
    
    self.entity_cache = entities
    return {
        self.chat_history_key: buffer,
        "entities": entity_summaries,
    }

def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context and update entity summaries."""
    super().save_context(inputs, outputs)
    
    chain = LLMChain(llm=self.llm, prompt=self.entity_summarization_prompt)
    
    # 为每个缓存的实体生成新摘要
    for entity in self.entity_cache:
        existing_summary = self.entity_store.get(entity, "")
        output = chain.predict(
            summary=existing_summary,
            entity=entity,
            history=buffer_string,
            input=input_data,
        )
        self.entity_store.set(entity, output.strip())
```

**Entity 提取 Prompt 示例**：

```
You are an AI assistant reading the transcript of a conversation between 
an AI and a human. Extract all of the proper nouns from the last line of 
conversation. As a guideline, a proper noun is generally capitalized.

Return the output as a single comma-separated list, or NONE if there is 
nothing of note to return.

EXAMPLE
Last line: "I'm working with Jane on the Langchain project."
Output: Jane, Langchain
```

**Entity 存储接口**：

```python
class BaseEntityStore(BaseModel, ABC):
    """Abstract base class for Entity store."""
    
    @abstractmethod
    def get(self, key: str, default: str | None = None) -> str | None: ...
    
    @abstractmethod
    def set(self, key: str, value: str | None) -> None: ...
    
    @abstractmethod
    def delete(self, key: str) -> None: ...
    
    @abstractmethod
    def exists(self, key: str) -> bool: ...
    
    @abstractmethod
    def clear(self) -> None: ...
```

**内置实现**：
- `InMemoryEntityStore`：内存存储
- `RedisEntityStore`：Redis 持久化
- `SQLiteEntityStore`：SQLite 持久化（带 SQL 注入防护）
- `UpstashRedisEntityStore`：Upstash Redis（无服务器）

**适用场景**：
- 需要跟踪对话中的人物、地点、概念
- CRM 或个性化 AI 助手
- 多轮对话的实体关系维护

### 3.9 VectorStoreRetrieverMemory（向量检索变体）

**位置**：`langchain_classic/memory/vectorstore_token_buffer_memory.py`

**特点**：结合令牌缓冲和向量存储，最近消息在缓冲，旧消息在向量库

```python
class ConversationVectorStoreTokenBufferMemory(ConversationTokenBufferMemory):
    """Conversation chat memory with token limit and vectordb backing.
    
    Recent messages are kept in memory buffer while older messages
    are stored in a VectorStore and retrieved based on relevance.
    """
```

### 3.10 SimpleMemory（静态内存）

**位置**：`langchain_classic/memory/simple.py`

**特点**：只读、不可变的内存，适合存储常量

```python
class SimpleMemory(BaseMemory):
    """Simple Memory.
    
    Simple memory for storing context or other information that shouldn't
    ever change between prompts.
    """
    
    memories: dict[str, Any] = {}

    def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, str]:
        return self.memories

    def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
        """Nothing should be saved or changed, my memory is set in stone."""
        pass
```

**适用场景**：
- 存储不变的系统提示或上下文
- 组合多个 Memory 时的常量信息

### 3.11 ReadOnlySharedMemory（只读包装）

**位置**：`langchain_classic/memory/readonly.py`

**特点**：包装另一个 Memory，使其只读

```python
class ReadOnlySharedMemory(BaseMemory):
    """Memory wrapper that is read-only and cannot be changed."""
    
    memory: BaseMemory

    def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, str]:
        """Load memory variables from memory."""
        return self.memory.load_memory_variables(inputs)

    def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
        """Nothing should be saved or changed."""
        pass
```

### 3.12 CombinedMemory（复合内存）

**位置**：`langchain_classic/memory/combined.py`

**特点**：聚合多个 Memory 实现的变量

```python
class CombinedMemory(BaseMemory):
    """Combining multiple memories' data together."""
    
    memories: list[BaseMemory]

    def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, str]:
        """Load all vars from sub-memories."""
        memory_data: dict[str, Any] = {}
        for memory in self.memories:
            data = memory.load_memory_variables(inputs)
            memory_data.update(data)
        return memory_data

    def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
        """Save context from this session for every memory."""
        for memory in self.memories:
            memory.save_context(inputs, outputs)
```

**约束**：
- 每个子 Memory 的变量名不能重复
- 使用时每个 ChatMemory 需要明确指定 `input_key`

---

## 4. ConversationBufferMemory 实现细节

### 4.1 完整源码

```python
class ConversationBufferMemory(BaseChatMemory):
    """A basic memory implementation that simply stores the conversation history.
    
    This stores the entire conversation history in memory without any
    additional processing.
    
    Note that additional processing may be required in some situations when the
    conversation history is too large to fit in the context window of the model.
    """

    human_prefix: str = "Human"
    ai_prefix: str = "AI"
    memory_key: str = "history"

    @property
    def buffer(self) -> Any:
        """String buffer of memory."""
        return self.buffer_as_messages if self.return_messages else self.buffer_as_str

    async def abuffer(self) -> Any:
        """String buffer of memory."""
        return (
            await self.abuffer_as_messages()
            if self.return_messages
            else await self.abuffer_as_str()
        )

    def _buffer_as_str(self, messages: list[BaseMessage]) -> str:
        return get_buffer_string(
            messages,
            human_prefix=self.human_prefix,
            ai_prefix=self.ai_prefix,
        )

    @property
    def buffer_as_str(self) -> str:
        """Exposes the buffer as a string in case return_messages is True."""
        return self._buffer_as_str(self.chat_memory.messages)

    async def abuffer_as_str(self) -> str:
        """Exposes the buffer as a string in case return_messages is True."""
        messages = await self.chat_memory.aget_messages()
        return self._buffer_as_str(messages)

    @property
    def buffer_as_messages(self) -> list[BaseMessage]:
        """Exposes the buffer as a list of messages in case return_messages is False."""
        return self.chat_memory.messages

    async def abuffer_as_messages(self) -> list[BaseMessage]:
        """Exposes the buffer as a list of messages in case return_messages is False."""
        return await self.chat_memory.aget_messages()

    @property
    def memory_variables(self) -> list[str]:
        """Will always return list of memory variables."""
        return [self.memory_key]

    @override
    def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, Any]:
        """Return history buffer."""
        return {self.memory_key: self.buffer}

    @override
    async def aload_memory_variables(self, inputs: dict[str, Any]) -> dict[str, Any]:
        """Return key-value pairs given the text input to the chain."""
        buffer = await self.abuffer()
        return {self.memory_key: buffer}
```

### 4.2 执行流程详解

#### 初始化

```python
memory = ConversationBufferMemory(
    memory_key="history",           # 返回时的 key 名称
    return_messages=False,          # 返回字符串而非消息对象
    human_prefix="User",            # 人类消息的前缀
    ai_prefix="Assistant",          # AI 消息的前缀
)
```

#### 加载阶段（Chain.invoke() → prep_inputs()）

```python
inputs = {"input": "你好"}
memory_vars = memory.load_memory_variables(inputs)
# 返回: {"history": ""}  (初始为空)

inputs = {**inputs, **memory_vars}
# 现在 inputs = {"input": "你好", "history": ""}
```

#### 保存阶段（Chain.invoke() → prep_outputs()）

```python
outputs = {"output": "你好！"}
memory.save_context(inputs, outputs)

# 内部过程：
# 1. _get_input_output() 提取输入输出字符串
# 2. 创建 HumanMessage("你好") 和 AIMessage("你好！")
# 3. 调用 chat_memory.add_messages() 添加到存储

# 再次加载
memory_vars = memory.load_memory_variables({})
# 返回: {"history": "User: 你好\nAssistant: 你好！"}
```

### 4.3 输出格式示例

#### return_messages=False 时

```python
buffer_as_str = """User: 你好
Assistant: 你好！
User: 今天天气如何
Assistant: 今天是晴天"""
```

#### return_messages=True 时

```python
buffer_as_messages = [
    HumanMessage(content="你好"),
    AIMessage(content="你好！"),
    HumanMessage(content="今天天气如何"),
    AIMessage(content="今天是晴天"),
]
```

### 4.4 关键设计决策

| 决策 | 原因 |
|------|------|
| 使用 `chat_memory` 而非直接列表 | 支持不同的持久化后端 |
| 分离 `buffer_as_str` 和 `buffer_as_messages` | 支持两种输出格式 |
| `human_prefix` / `ai_prefix` | 易于定制对话格式 |
| `memory_key` 可配置 | 支持多 Memory 组合（CombinedMemory） |

---

## 5. ConversationSummaryMemory 实现细节

### 5.1 核心机制

与 `ConversationBufferMemory` 不同，`ConversationSummaryMemory` 使用 LLM 持续维护摘要：

```python
class ConversationSummaryMemory(BaseChatMemory, SummarizerMixin):
    """Continually summarizes the conversation history.
    
    The summary is updated after each conversation turn.
    """
    
    buffer: str = ""  # 存储累积摘要
    memory_key: str = "history"
    
    # 继承自 SummarizerMixin
    human_prefix: str = "Human"
    ai_prefix: str = "AI"
    llm: BaseLanguageModel
    prompt: BasePromptTemplate = SUMMARY_PROMPT
    summary_message_cls: type[BaseMessage] = SystemMessage
```

### 5.2 LLM 摘要压缩过程

```python
def predict_new_summary(
    self,
    messages: list[BaseMessage],
    existing_summary: str,
) -> str:
    """Predict a new summary based on the messages and existing summary."""
    
    # 1. 将新消息转换为字符串
    new_lines = get_buffer_string(
        messages,
        human_prefix=self.human_prefix,
        ai_prefix=self.ai_prefix,
    )
    
    # 2. 使用 LLMChain 生成新摘要
    chain = LLMChain(llm=self.llm, prompt=self.prompt)
    
    # 3. 传入现有摘要和新行，让 LLM 补充
    return chain.predict(summary=existing_summary, new_lines=new_lines)
```

**默认摘要 Prompt**：

```python
_DEFAULT_SUMMARIZER_TEMPLATE = """Progressively summarize the lines of conversation provided, adding onto the previous summary returning a new summary.

EXAMPLE
Current summary:
The human asks what the AI thinks of artificial intelligence. The AI thinks artificial intelligence is a force for good.

New lines of conversation:
Human: Why do you think artificial intelligence is a force for good?
AI: Because artificial intelligence will help humans reach their full potential.

New summary:
The human asks what the AI thinks of artificial intelligence. The AI thinks artificial intelligence is a force for good because it will help humans reach their full potential.
END OF EXAMPLE

Current summary:
{summary}

New lines of conversation:
{new_lines}

New summary:"""

SUMMARY_PROMPT = PromptTemplate(
    input_variables=["summary", "new_lines"], 
    template=_DEFAULT_SUMMARIZER_TEMPLATE
)
```

### 5.3 保存流程

```python
def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context from this conversation to buffer."""
    
    # 1. 先调用父类保存，将消息添加到 chat_memory
    super().save_context(inputs, outputs)
    
    # 2. 获取最后添加的两条消息（最后的 human + AI 对）
    # 3. 使用 LLM 生成新摘要
    self.buffer = self.predict_new_summary(
        self.chat_memory.messages[-2:],  # 只用最新的两条
        self.buffer,
    )
```

### 5.4 加载流程

```python
def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, Any]:
    """Return history buffer."""
    
    if self.return_messages:
        # 返回单条 SystemMessage 包含摘要
        buffer: Any = [self.summary_message_cls(content=self.buffer)]
    else:
        # 返回纯文本摘要
        buffer = self.buffer
    
    return {self.memory_key: buffer}
```

### 5.5 执行示例

```python
llm = ChatOpenAI(model="gpt-4")
memory = ConversationSummaryMemory(
    llm=llm,
    memory_key="history",
    return_messages=False,
)

# 第一轮
memory.save_context(
    {"input": "我叫张三"},
    {"output": "很高兴认识你，张三！"}
)
# 摘要 → "用户介绍了他的名字是张三。"

# 第二轮
memory.save_context(
    {"input": "我在 OpenAI 工作"},
    {"output": "很棒！你在 AI 领域有重要的工作。"}
)
# 摘要 → "用户名叫张三，在 OpenAI 工作。助手表示对这个工作很印象深刻。"

# 加载
memory_vars = memory.load_memory_variables({})
# 返回: {"history": "用户名叫张三，在 OpenAI 工作。..."}
```

### 5.6 性能特性分析

| 特性 | ConversationBufferMemory | ConversationSummaryMemory |
|------|--------------------------|--------------------------|
| 上下文大小 | 随时间线性增长 | 压缩，缓慢增长 |
| LLM 调用 | 0 次 | 每轮 1 次 |
| 成本 | 低（仅增加上下文长度） | 中等（每轮一次 API 调用） |
| 精度 | 完全保真 | 可能丢失细节 |
| 适合对话长度 | < 4000 tokens | > 10000 tokens |

---

## 6. VectorStoreRetrieverMemory 实现细节

### 6.1 核心设计

```python
class VectorStoreRetrieverMemory(BaseMemory):
    """Vector Store Retriever Memory.
    
    Store the conversation history in a vector store and retrieves the relevant
    parts of past conversation based on the input.
    """
    
    retriever: VectorStoreRetriever = Field(exclude=True)
    memory_key: str = "history"
    input_key: str | None = None
    return_docs: bool = False
    exclude_input_keys: Sequence[str] = Field(default_factory=tuple)
```

**属性说明**：

| 属性 | 说明 |
|------|------|
| `retriever` | VectorStoreRetriever 实例（Chroma, Pinecone 等） |
| `memory_key` | 返回时的键名 |
| `input_key` | 输入中用于查询的字段 |
| `return_docs` | 是否返回 Document 对象（否则返回字符串） |
| `exclude_input_keys` | 保存时要排除的输入键（避免重复） |

### 6.2 加载阶段

```python
def load_memory_variables(
    self,
    inputs: dict[str, Any],
) -> dict[str, list[Document] | str]:
    """Return history buffer."""
    
    # 1. 确定用于查询的输入键
    input_key = self._get_prompt_input_key(inputs)
    
    # 2. 获取当前输入作为查询
    query = inputs[input_key]
    
    # 3. 向量化查询并从 vectorstore 检索相关文档
    docs = self.retriever.invoke(query)
    
    # 4. 转换为 memory 变量
    return self._documents_to_memory_variables(docs)

def _documents_to_memory_variables(
    self,
    docs: list[Document],
) -> dict[str, list[Document] | str]:
    """Convert documents to memory variables."""
    result: list[Document] | str
    if not self.return_docs:
        # 拼接所有文档的 page_content
        result = "\n".join([doc.page_content for doc in docs])
    else:
        result = docs
    return {self.memory_key: result}
```

### 6.3 保存阶段

```python
def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
    """Save context from this conversation to buffer."""
    
    # 1. 将输入输出格式化为 Document
    documents = self._form_documents(inputs, outputs)
    
    # 2. 添加到 vectorstore
    self.retriever.add_documents(documents)

def _form_documents(
    self,
    inputs: dict[str, Any],
    outputs: dict[str, str],
) -> list[Document]:
    """Format context from this conversation to buffer."""
    
    # 1. 过滤要排除的键
    exclude = set(self.exclude_input_keys)
    exclude.add(self.memory_key)  # 不保存摘要本身
    filtered_inputs = {k: v for k, v in inputs.items() if k not in exclude}
    
    # 2. 组合输入和输出为文本
    texts = [
        f"{k}: {v}"
        for k, v in list(filtered_inputs.items()) + list(outputs.items())
    ]
    page_content = "\n".join(texts)
    
    # 3. 创建 Document
    return [Document(page_content=page_content)]
```

### 6.4 使用示例

```python
from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings
from langchain_classic.memory import VectorStoreRetrieverMemory

# 初始化向量存储和检索器
embeddings = OpenAIEmbeddings()
vectorstore = Chroma(
    collection_name="conversation_memory",
    embedding_function=embeddings,
)
retriever = vectorstore.as_retriever(search_kwargs={"k": 3})

# 创建 Memory
memory = VectorStoreRetrieverMemory(
    retriever=retriever,
    memory_key="context",
    return_docs=False,  # 返回字符串
)

# 保存交互
memory.save_context(
    {"input": "我喜欢编程", "topic": "爱好"},
    {"output": "编程是一个很好的技能！"}
)

# 查询相关历史
memory_vars = memory.load_memory_variables({"input": "你知道我的爱好吗？"})
# 向量检索会找到包含"编程"或"爱好"的相关文档
# 返回: {"context": "input: 我喜欢编程\ntopic: 爱好\noutput: 编程是一个很好的技能！"}
```

### 6.5 向量存储集成方式

```python
# 典型的向量存储后端

# 1. Chroma (本地)
from langchain_chroma import Chroma
vectorstore = Chroma(
    collection_name="memories",
    embedding_function=embeddings,
    persist_directory="./chroma_db"  # 持久化
)

# 2. Pinecone (云)
from langchain_pinecone import Pinecone
vectorstore = Pinecone.from_documents(
    documents=[],
    embedding=embeddings,
    index_name="conversation-memory"
)

# 3. Weaviate (图数据库)
from langchain_weaviate import Weaviate
vectorstore = Weaviate.from_documents(
    documents=[],
    embedding=embeddings,
    class_name="ConversationMemory"
)
```

### 6.6 优缺点

| 特性 | VectorStoreRetrieverMemory |
|------|---------------------------|
| **优点** | |
| | 支持语义相似性检索，精准查找相关历史 |
| | 天然支持长对话（只检索需要的部分） |
| | 支持持久化（跨会话） |
| | 灵活的后端选择 |
| **缺点** | |
| | 每次加载都需要向量化（计算成本） |
| | 向量相似度可能不总是准确 |
| | 需要额外的向量库依赖 |
| | 初始化复杂度较高 |

---

## 7. Memory 与 Chain/Agent 的集成方式

### 7.1 Chain 中的集成点

**位置**：`langchain_classic/chains/base.py`

Chain 基类定义了与 Memory 的交互接口：

```python
class Chain(RunnableSerializable[dict[str, Any], dict[str, Any]], ABC):
    """Abstract base class for creating structured sequences of calls to components."""
    
    memory: BaseMemory | None = None
    """Optional memory object.
    Memory is a class that gets called at the start
    and at the end of every chain. At the start, memory loads variables and passes
    them along in the chain. At the end, it saves any returned variables.
    """
```

### 7.2 prep_inputs 中的 load_memory_variables

```python
def prep_inputs(self, inputs: dict[str, Any] | Any) -> dict[str, str]:
    """Prepare chain inputs, including adding inputs from memory.
    
    Args:
        inputs: Dictionary of raw inputs, or single input if chain expects
            only one param. Should contain all inputs specified in
            `Chain.input_keys` except for inputs that will be set by the chain's
            memory.
    
    Returns:
        A dictionary of all inputs, including those added by the chain's memory.
    """
    
    if not isinstance(inputs, dict):
        _input_keys = set(self.input_keys)
        if self.memory is not None:
            # 如果有 memory，则不需要 memory 提供的变量
            _input_keys = _input_keys.difference(self.memory.memory_variables)
        inputs = {next(iter(_input_keys)): inputs}
    
    # 加载 memory 变量并合并
    if self.memory is not None:
        external_context = self.memory.load_memory_variables(inputs)
        inputs = dict(inputs, **external_context)
    
    return inputs
```

**执行流程示例**：

```python
chain = ConversationChain(memory=ConversationBufferMemory())

# invoke 时
inputs = {"input": "你好"}

# Step 1: prep_inputs
# chain.input_keys = ["input", "history"]  # memory_variables 提供 "history"
# _input_keys = {"input"} 
# memory.load_memory_variables({"input": "你好"}) 
#   → {"history": ""}
# 合并后：{"input": "你好", "history": ""}

# Step 2: _call() 执行链逻辑
outputs = {"output": "你好！"}

# Step 3: prep_outputs
# memory.save_context(
#     {"input": "你好", "history": ""},
#     {"output": "你好！"}
# )
```

### 7.3 prep_outputs 中的 save_context

```python
def prep_outputs(
    self,
    inputs: dict[str, str],
    outputs: dict[str, str],
    return_only_outputs: bool = False,
) -> dict[str, str]:
    """Validate and prepare chain outputs, and save info about this run to memory.
    
    Args:
        inputs: Dictionary of chain inputs, including any inputs added by chain memory.
        outputs: Dictionary of initial chain outputs.
        return_only_outputs: Whether to only return the chain outputs.
    
    Returns:
        A dict of the final chain outputs.
    """
    
    self._validate_outputs(outputs)
    
    if self.memory is not None:
        # 保存输入输出对到 memory
        self.memory.save_context(inputs, outputs)
    
    if return_only_outputs:
        return outputs
    
    # 合并输入和输出返回
    return {**inputs, **outputs}
```

### 7.4 异步支持

```python
async def aprep_inputs(self, inputs: dict[str, Any] | Any) -> dict[str, str]:
    """Prepare chain inputs asynchronously."""
    # ... 类似的逻辑
    if self.memory is not None:
        external_context = await self.memory.aload_memory_variables(inputs)
        inputs = dict(inputs, **external_context)
    return inputs

async def aprep_outputs(
    self,
    inputs: dict[str, str],
    outputs: dict[str, str],
    return_only_outputs: bool = False,
) -> dict[str, str]:
    """Validate and prepare chain outputs asynchronously."""
    self._validate_outputs(outputs)
    if self.memory is not None:
        await self.memory.asave_context(inputs, outputs)
    if return_only_outputs:
        return outputs
    return {**inputs, **outputs}
```

### 7.5 key 机制详解

#### memory_variables 与 input_keys 的关系

```python
# ConversationChain 例
memory = ConversationBufferMemory(memory_key="history")
memory.memory_variables  # → ["history"]

chain = ConversationChain(memory=memory)
chain.input_keys  # → ["input", "history"]
chain.output_keys  # → ["output"]

# 当 invoke 时：
chain.invoke({"input": "..."})  # 只需提供 "input"
# "history" 会由 memory.load_memory_variables() 自动添加
```

#### BaseChatMemory 中的自动 key 推导

```python
def _get_input_output(
    self,
    inputs: dict[str, Any],
    outputs: dict[str, str],
) -> tuple[str, str]:
    """Extract input and output strings."""
    
    # 1. 推导 input_key
    if self.input_key is None:
        # 自动查找：输入中除了 memory_variables 外的唯一键
        prompt_input_key = get_prompt_input_key(inputs, self.memory_variables)
    else:
        prompt_input_key = self.input_key
    
    # 2. 推导 output_key
    if self.output_key is None:
        if len(outputs) == 1:
            output_key = next(iter(outputs.keys()))
        elif "output" in outputs:
            output_key = "output"
            warnings.warn(f"Multiple output keys, using 'output'")
        else:
            raise ValueError(f"Multiple output keys, must set output_key")
    else:
        output_key = self.output_key
    
    return inputs[prompt_input_key], outputs[output_key]
```

**get_prompt_input_key() 的实现**：

```python
def get_prompt_input_key(inputs: dict[str, Any], memory_variables: list[str]) -> str:
    """Get the prompt input key.
    
    Returns the single input key that is not in memory_variables.
    """
    # "stop" 是特殊键，忽略它
    prompt_input_keys = list(set(inputs).difference([*memory_variables, "stop"]))
    if len(prompt_input_keys) != 1:
        raise ValueError(f"One input key expected got {prompt_input_keys}")
    return prompt_input_keys[0]
```

---

## 8. 关键设计决策

### 8.1 human_prefix / ai_prefix 机制

**设计目的**：支持不同的对话格式和语言

```python
# 英文格式
memory = ConversationBufferMemory(
    human_prefix="Human",
    ai_prefix="AI",
)
# 输出: "Human: ...\nAI: ..."

# 中文格式
memory = ConversationBufferMemory(
    human_prefix="用户",
    ai_prefix="助手",
)
# 输出: "用户: ...\n助手: ..."

# 对话格式
memory = ConversationBufferMemory(
    human_prefix="Q",
    ai_prefix="A",
)
# 输出: "Q: ...\nA: ..."
```

**底层实现**（langchain_core）：

```python
def get_buffer_string(
    messages: list[BaseMessage],
    human_prefix: str = "Human",
    ai_prefix: str = "AI",
) -> str:
    """Get a string representation of message history."""
    string_messages = []
    for m in messages:
        if isinstance(m, HumanMessage):
            string_messages.append(f"{human_prefix}: {m.content}")
        elif isinstance(m, AIMessage):
            string_messages.append(f"{ai_prefix}: {m.content}")
        else:
            string_messages.append(f"{m.__class__.__name__}: {m.content}")
    return "\n".join(string_messages)
```

### 8.2 return_messages 的设计

**问题**：有些模型需要消息对象，有些只需要字符串

```python
# 适合聊天模型（需要结构化消息）
memory = ConversationBufferMemory(return_messages=True)
# 返回: list[BaseMessage]

# 适合文本生成模型（需要字符串）
memory = ConversationBufferMemory(return_messages=False)
# 返回: str
```

**灵活性优势**：同一个 Memory 实现支持两种用法

### 8.3 memory_key 的设计

**问题**：多个 Memory 组合时，如何避免键冲突？

```python
# 单个 Memory
memory1 = ConversationBufferMemory(memory_key="conversation")
memory1.memory_variables  # ["conversation"]

# CombinedMemory
combined = CombinedMemory(memories=[
    ConversationBufferMemory(memory_key="chat_history"),
    SimpleMemory(memories={"context": "background info"}),
])
combined.memory_variables  # ["chat_history", "context"]

# Chain 会要求提供所有 memory_variables
chain = LLMChain(
    llm=llm,
    prompt=PromptTemplate(
        input_variables=["chat_history", "context", "question"],
        template="..."
    ),
    memory=combined,
)
```

### 8.4 input_key / output_key 的自动推导

**设计思想**：尽可能减少显式配置

```python
# 情况 1：单输入单输出（自动推导）
chain.invoke({"input": "hello"})
outputs = {"output": "hi"}
# memory 自动推导：input_key="input", output_key="output"

# 情况 2：多输出（需要明确指定）
outputs = {"response": "hi", "confidence": 0.9}
memory = ConversationBufferMemory(output_key="response")
# 明确告诉 memory 用哪个输出

# 情况 3：多输入（需要明确指定）
inputs = {"query": "...", "history": "...", "context": "..."}
memory = ConversationBufferMemory(input_key="query")
# 明确告诉 memory 用哪个输入作为人类消息
```

---

## 9. 代码示例

### 9.1 基础使用：ConversationBufferMemory

```python
from langchain_openai import ChatOpenAI
from langchain_classic.memory import ConversationBufferMemory
from langchain_classic.chains.conversation import ConversationChain
from langchain_core.prompts import PromptTemplate

# 初始化组件
llm = ChatOpenAI(model="gpt-4", temperature=0.7)
memory = ConversationBufferMemory(
    memory_key="history",
    return_messages=False,
)

# 创建对话链
conversation = ConversationChain(
    llm=llm,
    memory=memory,
    prompt=PromptTemplate(
        input_variables=["input", "history"],
        template="""You are a helpful assistant.

Previous conversation:
{history}

New input from user:
{input}

Response:"""
    ),
)

# 多轮对话
response1 = conversation.invoke({"input": "Hello, my name is Alice"})
print(response1["output"])
# 输出: "Nice to meet you, Alice! How can I help you today?"

response2 = conversation.invoke({"input": "What's my name?"})
print(response2["output"])
# 输出: "Your name is Alice. How can I assist you?"

# 查看完整历史
print(memory.load_memory_variables({}))
# 输出: {
#     "history": "Human: Hello, my name is Alice\nAI: Nice to meet you, Alice!...\nHuman: What's my name?\nAI: Your name is Alice..."
# }
```

### 9.2 使用 ConversationSummaryMemory

```python
from langchain_openai import ChatOpenAI
from langchain_classic.memory import ConversationSummaryMemory
from langchain_classic.chains.conversation import ConversationChain

# 初始化
llm = ChatOpenAI(model="gpt-4")
memory = ConversationSummaryMemory(
    llm=llm,
    memory_key="history",
)

conversation = ConversationChain(
    llm=llm,
    memory=memory,
)

# 第一轮
conversation.invoke({"input": "I work at OpenAI as a researcher"})

# 第二轮
conversation.invoke({"input": "My favorite programming language is Python"})

# 第三轮
conversation.invoke({"input": "What do you know about me?"})

# 此时 memory.buffer 包含摘要而非完整历史
print(memory.buffer)
# 输出: "The user works at OpenAI as a researcher and their favorite programming language is Python."
```

### 9.3 使用 VectorStoreRetrieverMemory

```python
from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings
from langchain_classic.memory import VectorStoreRetrieverMemory

# 初始化向量存储
embeddings = OpenAIEmbeddings()
vectorstore = Chroma(
    collection_name="conversation_memory",
    embedding_function=embeddings,
    persist_directory="./chroma_data"
)
retriever = vectorstore.as_retriever(
    search_kwargs={"k": 3}  # 检索最相关的 3 个文档
)

# 创建 Memory
memory = VectorStoreRetrieverMemory(
    retriever=retriever,
    memory_key="related_memory",
)

# 保存交互
memory.save_context(
    {"input": "I studied computer science at MIT"},
    {"output": "MIT has an excellent CS program!"}
)

# 查询相关记忆
related = memory.load_memory_variables({"input": "Where did you go to school?"})
print(related["related_memory"])
# 输出: 基于向量相似度检索到的相关记忆
```

### 9.4 使用 ConversationEntityMemory

```python
from langchain_openai import ChatOpenAI
from langchain_classic.memory import ConversationEntityMemory

llm = ChatOpenAI(model="gpt-4")
memory = ConversationEntityMemory(
    llm=llm,
    memory_key="chat_history",
    k=3,  # 考虑最近 3 个消息对
)

# 对话 1
memory.save_context(
    {"input": "My name is John, I work at Google"},
    {"output": "Nice to meet you, John!"}
)

# 对话 2
memory.save_context(
    {"input": "I'm building an AI system"},
    {"output": "That sounds exciting!"}
)

# 加载时会提取实体
vars = memory.load_memory_variables({"input": "Tell me about yourself"})
print(vars)
# 输出:
# {
#     "chat_history": [...最近消息...],
#     "entities": {
#         "John": "John works at Google and is building an AI system",
#         "Google": "John works at Google"
#     }
# }
```

### 9.5 组合多个 Memory

```python
from langchain_classic.memory import (
    ConversationBufferMemory,
    SimpleMemory,
    CombinedMemory,
)

# 创建多个 Memory
chat_memory = ConversationBufferMemory(
    memory_key="chat_history",
    input_key="question",
)

context_memory = SimpleMemory(
    memories={
        "system_role": "You are a helpful AI assistant",
        "user_preferences": "The user prefers concise answers"
    }
)

# 组合
combined_memory = CombinedMemory(
    memories=[chat_memory, context_memory]
)

# 使用
chain = LLMChain(
    llm=llm,
    prompt=PromptTemplate(
        input_variables=["question", "chat_history", "system_role", "user_preferences"],
        template="""
{system_role}
Preferences: {user_preferences}

Previous conversation:
{chat_history}

Current question: {question}

Answer:"""
    ),
    memory=combined_memory,
)

# 所有 memory 变量都会被自动加载和保存
response = chain.invoke({"question": "What is AI?"})
```

### 9.6 自定义 Memory 实现

```python
from langchain_classic.base_memory import BaseMemory
from typing import Any, List

class CustomMemory(BaseMemory):
    """自定义 Memory 实现示例"""
    
    memories: dict[str, Any] = {}
    
    @property
    def memory_variables(self) -> List[str]:
        """返回提供的变量名"""
        return list(self.memories.keys())
    
    def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, Any]:
        """加载 Memory 变量"""
        return self.memories.copy()
    
    def save_context(self, inputs: dict[str, Any], outputs: dict[str, str]) -> None:
        """自定义保存逻辑"""
        # 只保存输入的第一个词
        first_word = list(inputs.values())[0].split()[0]
        if first_word not in self.memories:
            self.memories[first_word] = []
        self.memories[first_word].append(outputs)
    
    def clear(self) -> None:
        """清空 Memory"""
        self.memories = {}

# 使用
memory = CustomMemory()
memory.save_context({"input": "hello world"}, {"output": "hi"})
memory.save_context({"input": "hello there"}, {"output": "hey"})

print(memory.load_memory_variables({}))
# 输出: {"hello": [{"output": "hi"}, {"output": "hey"}]}
```

---

## 10. 优缺点分析

### 10.1 整体设计优势

| 优势 | 说明 |
|------|------|
| **灵活性** | 多种 Memory 实现支持不同场景 |
| **可组合性** | 支持 CombinedMemory 组合使用 |
| **异步支持** | 完整的 async/await 支持 |
| **持久化选项** | 支持内存、Redis、SQLite、向量库等 |
| **格式灵活** | 支持字符串和消息对象两种形式 |
| **易于扩展** | 清晰的抽象接口便于自定义实现 |

### 10.2 各实现的优缺点

#### ConversationBufferMemory

**优点**：
- 最简单、最直接
- 保留完整信息，无信息损失
- 无额外计算开销

**缺点**：
- 对长对话不友好
- 上下文长度受 token 限制
- 内存占用随时间增长

#### ConversationSummaryMemory

**优点**：
- 自动压缩，支持长对话
- 语义理解的摘要更有意义

**缺点**：
- 每轮需要 LLM 调用，成本高
- 可能丢失细节信息
- 摘要质量依赖 LLM 能力

#### ConversationTokenBufferMemory

**优点**：
- 基于实际 token 限制，可控
- 平衡了历史保留和上下文长度
- 自动剪枝，无需手动管理

**缺点**：
- 可能突然丢失大量历史（一条长消息）
- 需要 LLM 支持 token 计数
- 不够智能（不考虑语义重要性）

#### VectorStoreRetrieverMemory

**优点**：
- 支持语义相似性检索
- 天然适合长对话
- 支持持久化
- 灵活的后端选择

**缺点**：
- 每次加载需要向量化（计算成本）
- 依赖向量库和 embedding 模型
- 相似度可能不准确
- 初始化复杂

#### ConversationEntityMemory

**优点**：
- 结构化跟踪实体信息
- 适合需要用户信息维护的应用
- 支持实体级别的摘要

**缺点**：
- 实体提取需要 LLM（成本高）
- 提取准确性依赖 prompt 和模型
- 复杂度较高

### 10.3 设计局限性

#### 弃用警告

所有这些 Memory 实现从 LangChain v0.3.1 开始标记为弃用：

```python
@deprecated(
    since="0.3.1",
    removal="2.0.0",
    alternative="langchain.agents.create_agent",
    addendum=(
        "For agents that need to remember prior interactions, use "
        "`create_agent` with checkpointing or the `Store` API."
    ),
)
```

**弃用原因**：
- 这些 Memory 实现是在聊天模型没有原生工具调用能力之前设计的
- 现代 LangChain 推荐使用 `create_agent` 配合 checkpointing 或 `Store` API
- 新设计更灵活，更好地支持工具调用和状态管理

#### 工具调用不兼容性

```python
@deprecated(
    since="0.3.1",
    removal="2.0.0",
    alternative="langchain.agents.create_agent",
    addendum=(
        "**ATTENTION** This abstraction was created prior to when chat models had
        native tool calling capabilities. It does **NOT** support native tool calling 
        capabilities for chat models and will fail SILENTLY if used with a chat model 
        that has native tool calling."
    ),
)
```

### 10.4 推荐使用场景

| 场景 | 推荐方案 |
|------|---------|
| 新项目 | 使用 `create_agent` + checkpointing |
| 简单对话 | ConversationBufferMemory |
| 长对话（成本无限） | ConversationSummaryMemory |
| 长对话（成本有限） | ConversationTokenBufferMemory |
| 需要语义检索 | VectorStoreRetrieverMemory |
| 需要实体跟踪 | ConversationEntityMemory |
| 需要多 Memory | CombinedMemory |

---

## 总结

LangChain 的 Memory 系统设计优雅、灵活，通过分层抽象和多种实现支持了多样化的对话管理需求。核心机制是通过 `load_memory_variables()` 和 `save_context()` 两个接口与 Chain 集成，实现对话历史的加载和保存。

关键创新包括：
1. **分离的关注点**：Message 存储与 Memory 管理解耦
2. **灵活的格式支持**：同时支持字符串和消息对象
3. **自动 key 推导**：减少显式配置
4. **异步优先**：现代 Python 应用的需求
5. **可组合的设计**：CombinedMemory 支持多 Memory 协作

然而，由于现代 LLM 的工具调用能力，这套系统已被 LangChain 团队标记为弃用，新项目应使用 `create_agent` + checkpointing 或 `Store` API 等新方案。
