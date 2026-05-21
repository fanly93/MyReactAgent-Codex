# Quickstart: Agent Memory System（Phase 3）

**Branch**: `004-memory-system` | **Date**: 2026-05-12  
**完成标志**: `examples/02_memory_agent.py` 端到端运行成功

---

## 场景 1：精确 Token 截断（US1 核心功能）

```python
from myreactagent import ReactAgent
from myreactagent.memory.conversation import ConversationMemory
from myreactagent.memory.token_counter import TokenCounter

# 创建精确 token 计数的对话记忆（Phase 3 默认行为）
token_counter = TokenCounter(model="gpt-4o-mini")
memory = ConversationMemory(
    max_messages=20,         # 消息数上限（向后兼容）
    max_tokens=4000,         # token 数上限（Phase 3 新增）
    token_counter=token_counter,
    keep_last_n=6,
)

agent = ReactAgent(
    tools=[...],
    system_prompt="你是一个帮助用户的助手。",
    max_tokens=4000,
    token_counter=token_counter,
)

# 运行：超长对话自动截断，工具调用原子对保护
result = await agent.arun("请帮我分析这段很长的代码...")
```

**验证方式（SC-001、SC-002）**:
```python
# 检查实际 token 数未超限
messages = agent._memory.get_messages()
actual_tokens = token_counter.count_messages(messages)
assert actual_tokens <= 4000
```

---

## 场景 2：LLM 摘要压缩（US1 可选功能）

```python
from myreactagent.memory.compression.summarizer import ContextSummarizer
from myreactagent.llm.client import LLMClient

llm = LLMClient(model="gpt-4o-mini")
summarizer = ContextSummarizer(llm=llm, max_summary_tokens=300)

memory = ConversationMemory(
    max_tokens=4000,
    token_counter=TokenCounter(model="gpt-4o-mini"),
    strategy="summarize",    # 开启 LLM 摘要压缩（默认 "sliding_window"）
    summarizer=summarizer,
)
```

**摘要压缩行为**:
- 对话历史超过 4000 tokens 时自动触发
- 保护区（system + 工具对 + 最近 6 条）不压缩
- 摘要 LLM 调用失败时自动回退到滑动窗口截断

---

## 场景 3：跨会话长期记忆——默认内存实现（US2 核心功能）

```python
from myreactagent import ReactAgent
from myreactagent.memory.service.in_memory import InMemoryMemoryService

# 创建内存长期记忆服务（零依赖，开发调试用）
memory_service = InMemoryMemoryService()

agent = ReactAgent(
    tools=[...],
    system_prompt="你是一个帮助用户的助手。",
    memory_service=memory_service,   # 注入长期记忆服务
    auto_archive=True,               # 默认：run() 完成后自动归档
    user_id="user_alice",            # 用户标识
)

# 第一次会话
result1 = await agent.arun("我的代码风格偏好是 Google Python Style Guide")
# → run() 完成后自动归档本次消息到 memory_service

# 第二次会话（可以是同一 Agent 实例，也可以是新实例共享 memory_service）
result2 = await agent.arun("帮我写一个排序函数")
# → run() 开始前自动检索相关记忆，注入"代码风格偏好"上下文
# → Agent 回复中自然体现 Google Python Style Guide 风格
```

**验证方式（SC-003、SC-004）**:
```python
# 验证记忆已归档
entries = await memory_service.search(
    user_id="user_alice",
    query="代码风格",
    top_k=3,
)
assert len(entries) > 0
assert all(e.user_id == "user_alice" for e in entries)

# 验证用户隔离
bob_entries = await memory_service.search(
    user_id="user_bob",
    query="代码风格",
)
assert len(bob_entries) == 0  # Alice 的记忆对 Bob 不可见
```

---

## 场景 4：向量语义检索——内置 ChromaDB 适配器（US2 可选增强）

```python
# 需安装：pip install myreactagent[chroma]
from myreactagent.memory.service.chroma import ChromaMemoryService
from myreactagent.llm.client import LLMClient

llm = LLMClient(model="gpt-4o-mini")
memory_service = ChromaMemoryService(llm=llm)  # 可选内置 ChromaDB 适配器

agent = ReactAgent(
    tools=[...],
    system_prompt="你是一个帮助用户的助手。",
    memory_service=memory_service,
    user_id="user_alice",
)

# 使用方式与 InMemoryMemoryService 完全相同，因为二者都实现 BaseMemoryService
result = await agent.arun("帮我回忆上次讨论的项目背景")
```

开发者也可以自行实现 `BaseMemoryService`，接入 FAISS、Milvus、Pinecone、Qdrant、pgvector、Redis、PostgreSQL 或任意自定义存储。

---

## 场景 5：手动控制归档（auto_archive=False）

```python
agent = ReactAgent(
    memory_service=memory_service,
    auto_archive=False,   # 不自动归档
    user_id="user_alice",
)

result = await agent.arun("这是一次测试对话，不需要归档")
# → run() 完成后不自动归档

# 手动决定归档重要对话
if should_archive:
    await memory_service.add_session(
        session_id="manual_session_001",
        user_id="user_alice",
        messages=agent._memory.get_messages(),
    )
```

---

## 场景 6：主动记忆召回工具（US3）

```python
from myreactagent.tools.memory import RecallMemoryTool  # Phase 3 P3 新增

recall_tool = RecallMemoryTool(
    memory_service=memory_service,
    user_id="user_alice",
    top_k=3,
)

agent = ReactAgent(
    tools=[recall_tool, ...other_tools...],
    system_prompt="你是一个帮助用户的助手。如需查询历史记忆，请使用 recall_memory 工具。",
    memory_service=memory_service,
    user_id="user_alice",
)

# Agent 在推理过程中自主决定调用 recall_memory 工具
result = await agent.arun("上次那个 API 配置还有效吗？")
# → Agent 推理：需要查询历史 → 调用 recall_memory("API 配置")
# → 获取相关记忆 → 基于记忆给出答案
```

---

## 场景 7：Callback 监控记忆操作（FR-015）

```python
from myreactagent.callbacks.base import BaseCallbackHandler
from myreactagent.schemas.events import CallbackEvent

class MemoryMonitor(BaseCallbackHandler):
    def on_memory_search_start(self, event: CallbackEvent) -> None:
        print(f"[Memory] 开始检索: query={event.data['query']}")

    def on_memory_search_end(self, event: CallbackEvent) -> None:
        print(f"[Memory] 检索完成: {event.data['results_count']} 条结果, "
              f"耗时 {event.data['elapsed_ms']:.1f}ms")

    def on_memory_add(self, event: CallbackEvent) -> None:
        print(f"[Memory] 归档完成: session={event.data['session_id']}, "
              f"{event.data['messages_count']} 条消息")

agent = ReactAgent(
    memory_service=memory_service,
    callbacks=[MemoryMonitor()],
    user_id="user_alice",
)
```

---

## Phase 3 完成标志

```bash
# 运行 Phase 3 完成门控示例
.venv/bin/python examples/02_memory_agent.py

# 预期输出（跨两次 run() 的记忆连贯性）：
# [Run 1] 用户: 我偏好 Google Python Style Guide
# [Run 1] Agent: 好的，我已记录...
# [Run 2] 用户: 帮我写个排序函数
# [Run 2] Agent: 好的，按照 Google Python Style Guide 风格...（体现记忆）

# 运行单元测试
.venv/bin/python -m pytest tests/ -v -m "not integration"

# 运行集成测试（需真实 API Key）
RUN_INTEGRATION_TESTS=1 .venv/bin/python -m pytest tests/ -v -m integration
```
