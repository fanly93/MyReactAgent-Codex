# LangGraph Memory/Checkpoint 系统深度源码分析报告

> **分析框架**：LangGraph（`reference_projects/langgraph`）  
> **分析日期**：2026-05-12  
> **核心结论**：LangGraph 采用 "State as Memory" 哲学，Checkpoint 机制是其记忆系统的核心

---

## 一、Memory 系统架构概述

LangGraph 的 Memory 系统采用**状态即记忆（State as Memory）**的哲学，与 LangChain 传统的外部记忆管理方式截然不同。

**核心理念：**
- **单一真实源（Single Source of Truth）**：图的状态（State）本身就是完整的内存表示，无需额外的记忆系统
- **Checkpoint 驱动的持久化**：通过 Checkpoint 机制将每一步的状态快照保存到持久化存储
- **Thread ID 会话隔离**：通过 `thread_id` 标识不同的对话或工作流线程，支持多用户并发
- **两层记忆模型**：
  - **短期记忆（In-memory Channels）**：当前执行循环中的实时状态
  - **长期记忆（Persistent Checkpoints）**：跨会话持久化的历史快照

**关键文件位置：**
- `libs/checkpoint/` — 核心 Checkpoint 接口
- `libs/langgraph/langgraph/graph/state.py` — StateGraph 状态管理
- `libs/langgraph/langgraph/pregel/_checkpoint.py` — Checkpoint 创建与恢复逻辑

---

## 二、Checkpoint 系统设计

### 2.1 BaseCheckpointSaver 抽象接口

`BaseCheckpointSaver` 是所有 Checkpoint 实现的基类，定义了统一的持久化合约：

```python
class BaseCheckpointSaver(Generic[V]):
    """
    核心方法：
    - get_tuple(config) -> CheckpointTuple | None
    - put(config, checkpoint, metadata, new_versions) -> RunnableConfig
    - list(config, filter, before, limit) -> Iterator[CheckpointTuple]
    - put_writes(config, writes, task_id, task_path) -> None
    """
    serde: SerializerProtocol = JsonPlusSerializer()

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """根据 thread_id 和 checkpoint_id 获取检查点"""
        raise NotImplementedError

    def put(self, config: RunnableConfig, checkpoint: Checkpoint,
            metadata: CheckpointMetadata, new_versions: ChannelVersions) -> RunnableConfig:
        """保存新的检查点快照"""
        raise NotImplementedError

    def list(self, config: RunnableConfig | None, ...) -> Iterator[CheckpointTuple]:
        """列出符合条件的检查点（用于时间旅行调试）"""
        raise NotImplementedError

    def put_writes(self, config: RunnableConfig, writes: Sequence[tuple[str, Any]],
                   task_id: str, task_path: str = "") -> None:
        """保存中间写入，用于 DeltaChannel 增量重放"""
        raise NotImplementedError
```

### 2.2 核心方法解析

**get_tuple(config) - 读取检查点：**
```python
config = {
    "configurable": {
        "thread_id": "user-123",           # 会话标识
        "checkpoint_ns": "",               # 命名空间（多路径场景）
        "checkpoint_id": "uuid6-string"    # 特定检查点版本
    }
}
checkpoint_tuple = saver.get_tuple(config)
# 返回 CheckpointTuple(
#     config=config,
#     checkpoint=Checkpoint(...),        # 完整状态快照
#     metadata=CheckpointMetadata(...),  # 元数据（步数、来源等）
#     parent_config=config | None,       # 父检查点（用于链式恢复）
#     pending_writes=[...]               # 未应用的中间写入
# )
```

---

## 三、MemorySaver（内存）实现细节

### 3.1 数据结构设计

```python
class InMemorySaver(BaseCheckpointSaver[str]):
    # 多层嵌套字典：thread_id -> checkpoint_ns -> checkpoint_id -> checkpoint_tuple
    storage: defaultdict[str, dict[str, dict[str, tuple[tuple[str, bytes], ...]]]]

    # 中间写入：(thread_id, checkpoint_ns, checkpoint_id) -> {(task_id, idx): write_data}
    writes: defaultdict[tuple[str, str, str], dict[tuple[str, int], ...]]

    # Blob 存储：(thread_id, checkpoint_ns, channel, version) -> (type, bytes)
    blobs: dict[tuple[str, str, str, str | int | float], tuple[str, bytes]]
```

### 3.2 关键实现方法

**get_tuple() 的内存实现：**
```python
def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
    thread_id = config["configurable"]["thread_id"]
    checkpoint_ns = config["configurable"].get("checkpoint_ns", "")

    if checkpoint_id := get_checkpoint_id(config):
        if saved := self.storage[thread_id][checkpoint_ns].get(checkpoint_id):
            checkpoint_bytes, metadata_bytes, parent_id = saved
            checkpoint_ = self.serde.loads_typed(checkpoint_bytes)
            channel_values = self._load_blobs(
                thread_id, checkpoint_ns, checkpoint_["channel_versions"]
            )
            return CheckpointTuple(
                config=config,
                checkpoint={**checkpoint_, "channel_values": channel_values},
                metadata=self.serde.loads_typed(metadata_bytes),
                parent_config=self._build_parent_config(thread_id, checkpoint_ns, parent_id),
                pending_writes=self._load_pending_writes(...)
            )
    else:
        if checkpoints := self.storage[thread_id][checkpoint_ns]:
            checkpoint_id = max(checkpoints.keys())  # UUID6 递增，可用于排序
```

**put() 的内存实现：**
```python
def put(self, config, checkpoint, metadata, new_versions) -> RunnableConfig:
    thread_id = config["configurable"]["thread_id"]
    checkpoint_ns = config["configurable"]["checkpoint_ns"]
    values = c.pop("channel_values")

    for k, v in new_versions.items():
        self.blobs[(thread_id, checkpoint_ns, k, v)] = (
            self.serde.dumps_typed(values[k]) if k in values else ("empty", b"")
        )

    self.storage[thread_id][checkpoint_ns].update({
        checkpoint["id"]: (
            self.serde.dumps_typed(c),
            self.serde.dumps_typed(metadata),
            config["configurable"].get("checkpoint_id")
        )
    })
    return {"configurable": {"thread_id": thread_id, "checkpoint_ns": checkpoint_ns,
                             "checkpoint_id": checkpoint["id"]}}
```

### 3.3 性能特征

| 特性 | 性能 | 备注 |
|------|------|------|
| get_tuple | O(1) 哈希查询 | 三层嵌套字典，直接访问 |
| put | O(C) | C = 通道数，序列化开销 |
| list | O(N log N) | N = 检查点数，需排序 |
| 内存占用 | 无界 | 所有状态永久驻留内存 |
| 并发支持 | 否 | Python GIL 限制 |

---

## 四、SQLite/PostgreSQL 持久化实现

### 4.1 SQLite 数据库 Schema

```sql
-- 主检查点表
CREATE TABLE checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    type TEXT,
    checkpoint BLOB,
    metadata BLOB,
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);

-- 写入日志（中间步骤）
CREATE TABLE writes (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    channel TEXT NOT NULL,
    type TEXT,
    value BLOB,
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
```

### 4.2 SQLite vs PostgreSQL 对比

| 特性 | SQLite | PostgreSQL |
|------|--------|-----------|
| 并发写入 | 有限（全表锁） | 行级锁 |
| DeltaChannel 查询 | Python 遍历 | SQL 两阶段优化 |
| JSONB 支持 | 否 | 是 |
| TTL 支持 | 否 | 是（通过触发器） |
| 扩展性 | 小型应用 | 大规模系统 |

---

## 五、Checkpoint 数据结构完整 Schema

```python
class Checkpoint(TypedDict):
    v: int                                 # 版本（当前=1）
    id: str                                # UUID6，单调递增，用于排序
    ts: str                                # ISO 8601 时间戳
    channel_values: dict[str, Any]         # 通道值映射
    channel_versions: ChannelVersions      # {通道名: 版本号}
    versions_seen: dict[str, ChannelVersions]  # {节点名: {通道: 版本}}
    updated_channels: list[str] | None     # 本次更新修改的通道列表

class CheckpointMetadata(TypedDict, total=False):
    source: Literal["input", "loop", "update", "fork"]
    step: int      # -1 for initial, 0 for first loop, n for nth
    parents: dict[str, str]
    run_id: str
    delta_updates_since_snapshot: dict[str, int]

class CheckpointTuple(NamedTuple):
    config: RunnableConfig
    checkpoint: Checkpoint
    metadata: CheckpointMetadata
    parent_config: RunnableConfig | None
    pending_writes: list[PendingWrite] | None
```

---

## 六、thread_id 会话隔离机制

```python
# 用户 A 的会话
config_a = {"configurable": {"thread_id": "user-alice-session-1", "checkpoint_ns": ""}}

# 用户 B 的会话
config_b = {"configurable": {"thread_id": "user-bob-session-1", "checkpoint_ns": ""}}

# 完全独立的检查点链
graph.invoke(input_a, config_a)
graph.invoke(input_b, config_b)
```

**内存隔离实现：**
```python
storage: defaultdict[str, dict[str, dict[str, ...]]]
#        thread_id -> checkpoint_ns -> checkpoint_id -> data
```

---

## 七、StateGraph 状态流转

### 7.1 State Schema 定义

```python
from typing_extensions import Annotated, TypedDict
from langgraph.graph.message import add_messages

class State(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]  # 有 reducer 的通道
    x: int                                                  # 普通通道（LastValue）
```

### 7.2 add_messages Reducer

`add_messages` 是 LangGraph 内置的消息合并函数，实现了幂等消息追加：
- 新消息追加到列表末尾
- 通过 `id` 检测重复消息，自动去重
- 支持 `RemoveMessage` 删除指令

### 7.3 Channel 版本管理

```python
checkpoint["channel_versions"] = {
    "messages": 5,   # 第 5 次更新
    "user_input": 2,
}
checkpoint["versions_seen"] = {
    "node_a": {"messages": 3, "user_input": 1},
    "node_b": {"messages": 5, "user_input": 2},
}
# if versions_seen[node][channel] < channel_versions[channel]: re-run(node)
```

---

## 八、短期 vs 长期记忆

### 8.1 短期记忆（In-Memory Channels）

- **生命周期**：执行期间存在，执行结束后丢失
- **实现**：Pregel 执行引擎中的活跃通道副本
- **特点**：快速（内存访问），但单次执行内有效

### 8.2 长期记忆（Persistent Checkpoints）

```python
config = {"configurable": {"thread_id": "user-123"}}

# 调用 1：启动对话，自动保存 checkpoint_1
result1 = graph.invoke({"messages": [user_msg_1]}, config)

# 调用 2：加载 checkpoint_1，继续对话，保存 checkpoint_2
result2 = graph.invoke({"messages": [user_msg_2]}, config)

# 时间旅行：回到 checkpoint_1
past_state = graph.get_state(
    {"configurable": {"thread_id": "user-123", "checkpoint_id": "checkpoint_1_id"}}
)
```

---

## 九、Store API（跨线程记忆）

### 9.1 Store vs Checkpoint 的区别

| 特性 | Store | Checkpoint |
|------|-------|-----------|
| 用途 | 跨线程共享数据（全局知识库） | 单线程执行状态 |
| 隔离 | 支持多级命名空间 | 按 thread_id 隔离 |
| 生命周期 | 长期持久化 | 每次执行快照 |
| 例子 | 用户档案、文档库 | 对话历史、当前状态 |

### 9.2 BaseStore 接口

```python
class BaseStore(ABC):
    def get(self, namespace: tuple[str, ...], key: str) -> Item | None: ...
    def put(self, namespace: tuple[str, ...], key: str, value: dict) -> None: ...
    def search(self, namespace_prefix: tuple[str, ...],
               query: str | None = None, filter: dict = None,
               limit: int = 10, offset: int = 0) -> list[SearchItem]: ...
    def list_namespaces(self, ...) -> list[tuple[str, ...]]: ...
```

### 9.3 操作类型

```python
# 精确获取
GetOp(namespace=("users", "alice"), key="preferences")

# 存储/更新
PutOp(namespace=("documents", "user-123"), key="doc-456",
      value={"title": "...", "content": "..."},
      index=["title", "content"],   # 用于向量搜索
      ttl=1440)                     # 24小时过期

# 语义搜索
SearchOp(namespace_prefix=("documents",), query="technical docs",
         filter={"status": "published"}, limit=20)
```

---

## 十、与 LangChain Memory 的对比

| 维度 | LangChain Memory | LangGraph Checkpoint |
|-----|----------------|-------------------|
| 架构 | 链 + 记忆（二分） | 图 + 状态（一体化） |
| 数据结构 | Buffer、KV、实体等 | TypedDict/BaseModel |
| 持久化 | 手动（需要外部 DB） | 自动（集成 Checkpointer） |
| 多用户 | 应用层处理 | 原生支持（thread_id） |
| 版本控制 | 否 | 是（完整 Checkpoint 历史） |
| 时间旅行 | 否 | 是（list + replay） |
| 当前状态 | v0.3.1 起弃用 | 主推方案 |

---

## 十一、代码示例

### 带 Checkpoint 的对话机器人

```python
from langgraph.graph import StateGraph, START
from langgraph.checkpoint.memory import InMemorySaver
from langchain_core.messages import BaseMessage, HumanMessage
from typing_extensions import Annotated, TypedDict
from langgraph.graph.message import add_messages

class State(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]

def chatbot(state: State) -> dict:
    return {"messages": [HumanMessage(content=f"Echo: {state['messages'][-1].content}")]}

graph = StateGraph(State)
graph.add_node("chatbot", chatbot)
graph.set_entry_point("chatbot")
graph.set_finish_point("chatbot")

memory = InMemorySaver()
compiled = graph.compile(checkpointer=memory)

config1 = {"configurable": {"thread_id": "user-1"}}
compiled.invoke({"messages": [HumanMessage(content="Hello")]}, config1)
result = compiled.invoke({"messages": [HumanMessage(content="How are you?")]}, config1)
# 包含完整的对话历史
```

### 数据库持久化

```python
from langgraph.checkpoint.sqlite import SqliteSaver
import sqlite3

conn = sqlite3.connect("checkpoints.db", check_same_thread=False)
checkpointer = SqliteSaver(conn)
compiled = graph.compile(checkpointer=checkpointer)
```

### 时间旅行

```python
# 列出完整历史
checkpoints = list(compiled.checkpointer.list(config))

# 回到过去某个版本分支
past_config = {"configurable": {
    "thread_id": "user-123",
    "checkpoint_id": checkpoints[1].config["configurable"]["checkpoint_id"]
}}
result_branch = compiled.invoke({"input": "alternative step"}, past_config)
```

---

## 十二、优缺点分析

**优势：**
1. 架构清晰——State 承载所有记忆，单一真实源
2. 自动 Checkpoint，无需手动管理
3. 完整版本历史，支持时间旅行和分支
4. 原生多用户并发（thread_id 隔离）
5. DeltaChannel 减少长对话存储占用
6. Store API 补充跨线程全局知识库

**劣势：**
1. InMemorySaver 不适合生产（无并发保护）
2. 每步 Checkpoint 导致高 IO
3. Channel、Reducer、DeltaChannel 概念较多，学习曲线
4. 大规模状态需要维护数据库表
