# DeepAgents 框架 Memory 系统深度源码分析报告

> **分析框架**：DeepAgents（`reference_projects/deepagents`）  
> **分析日期**：2026-05-12  
> **核心结论**：DeepAgents 以 AGENTS.md 文件为载体，通过 MemoryMiddleware 实现 Agent 自主管理的长期记忆

---

## 一、框架定位与架构概述

**DeepAgents** 是由 LangChain 开发的"电池内置"Agent 框架，核心特性是提供开箱即用的生产级 Agent 能力，包括规划、文件系统访问、子 Agent 委派和上下文管理。框架基于 LangGraph 构建，支持流式处理、检查点保存和持久化。

**关键定位：**
- **面向 AI Agent 的完整工具链**：集成了文件操作、任务分解、Shell 执行等能力
- **中间件驱动架构**：基于 `AgentMiddleware` 系统，支持灵活的能力堆叠
- **LangGraph 原生**：所有 Agent 都是编译后的 LangGraph 状态图

---

## 二、Memory 系统概述

DeepAgents 实现了一套**轻量级但强大的 Memory 系统**，核心思想是：
- Memory 是**可加载的上下文信息**，而非对话历史
- Memory 文件采用 **AGENTS.md** 规范（参考 https://agents.md/）
- Memory 在 Agent 启动时加载一次，注入系统提示词中

**核心 Memory 组件：**
- `MemoryMiddleware`：负责加载和管理记忆
- `StateBackend`：临时存储（单线程内有效）
- `StoreBackend`：持久存储（跨线程）

---

## 三、状态管理机制

**DeepAgents 的状态管理采用分层设计：**

```
┌─────────────────────────────────────────────┐
│  LangGraph State 顶层                        │
├─────────────────────────────────────────────┤
│ MemoryState {                                │
│   messages: list[BaseMessage]                │
│   memory_contents: dict[str, str]  (private) │
│   files: dict[str, FileData]                 │
│ }                                            │
└─────────────────────────────────────────────┘
```

**PrivateStateAttr 机制：**

```python
class MemoryState(AgentState):
    memory_contents: NotRequired[Annotated[dict[str, str], PrivateStateAttr]]
```

Memory 内容被标记为 `PrivateStateAttr`，不被序列化到检查点——Memory 仅在当前执行上下文中有效，不持久化到 LangGraph checkpoint。

---

## 四、会话历史与 Memory 的关系

**重要区别**：DeepAgents 中，Memory 和对话历史是**分离**的：

| 维度 | Memory | 对话历史 |
|------|--------|---------|
| 存储位置 | AGENTS.md 文件 | messages 状态通道 |
| 加载时机 | Agent 启动时，一次性 | 每轮对话都包含 |
| 更新方式 | Agent 通过 `edit_file` 工具主动更新 | 自动积累 |
| 范围 | 项目级或用户级全局上下文 | 单个线程/对话的历史 |

---

## 五、持久化方案

DeepAgents 提供**两层持久化架构：**

### 5.1 StateBackend（临时存储）

```python
class StateBackend(BackendProtocol):
    """Files persist within a conversation thread but not across threads."""
```

- 文件存储在 LangGraph 的 `files` 状态通道中
- 支持读写一致性（`fresh=True` 实现单个 superstep 内的读写同步）
- **仅在当前线程内有效**

### 5.2 StoreBackend（持久存储）

```python
class StoreBackend(BackendProtocol):
    """Files are organized via namespaces and persist across all threads."""
```

- 基于 LangGraph 的 `BaseStore` 接口
- 支持命名空间隔离（`tuple[str, ...]`）
- **支持跨线程持久化**
- 支持异步操作（`aread`, `awrite`, `aedit`）

**命名空间工厂示例：**
```python
def _assistant_id_namespace(rt: Runtime) -> tuple[str, ...]:
    """Scope by assistant_id for multi-user isolation."""
    assistant_id = rt.server_info.assistant_id if rt.server_info else None
    if assistant_id:
        return (assistant_id, "filesystem")
    return ("filesystem",)
```

### 5.3 复合后端

```python
backend = CompositeBackend(
    backends=[
        StateBackend(),
        StoreBackend(namespace=_assistant_id_namespace)
    ]
)
```

---

## 六、MemoryMiddleware 工作流程

```
1. before_agent() / abefore_agent()
   ↓
   从 sources 列表加载所有 .md 文件
   ↓
   存储到 state["memory_contents"] dict

2. modify_request()
   ↓
   格式化 memory_contents 为系统提示片段
   ↓
   注入到模型请求的系统消息

3. wrap_model_call() / awrap_model_call()
   ↓
   调用修改后的请求
   ↓
   返回模型响应
```

**系统提示词注入（`MEMORY_SYSTEM_PROMPT`）：**

```xml
<agent_memory>
{formatted_memory_content}
</agent_memory>

<memory_guidelines>
Learning from feedback:
- One of your MAIN PRIORITIES is to learn from interactions
- When you need to remember something, updating memory must be your FIRST action
- Look for underlying principles behind corrections
...
</memory_guidelines>
```

**Memory 加载逻辑：**

```python
def before_agent(self, state, runtime, config):
    if "memory_contents" in state:
        return None  # 幂等性检查

    backend = self._get_backend(state, runtime, config)
    results = backend.download_files(list(self.sources))

    contents = {}
    for path, response in zip(self.sources, results):
        if response.error and response.error != "file_not_found":
            raise ValueError(f"Failed to download {path}")
        if response.content:
            contents[path] = response.content.decode("utf-8")

    return MemoryStateUpdate(memory_contents=contents)
```

---

## 七、ACP 协议中的状态设计

**Agent Client Protocol (ACP)** 在 `deepagents_acp/server.py` 中实现：

```python
@dataclass(frozen=True, slots=True)
class AgentSessionContext:
    cwd: str
    mode: str
    model: str | None = None
```

ACP 服务器作为 Agent 的适配器，不直接管理 Memory；Memory 的加载和持久化由底层 DeepAgents 框架负责。

---

## 八、与其他框架的独特设计选择

| 特性 | DeepAgents | 其他框架 |
|------|-----------|---------|
| Memory 格式 | AGENTS.md（Markdown） | JSON 或纯文本 |
| Memory 更新 | Agent 通过 `edit_file` 主动更新 | 外部系统管理或自动总结 |
| 状态隔离 | PrivateStateAttr 不序列化 | 通常完整序列化状态 |
| 持久化选项 | State/Store/Composite 灵活组合 | 单一固定方案 |
| 命名空间隔离 | 多维度（用户、助手、模块） | 通常基于 session_id |
| Prompt Caching | 支持 ephemeral cache control（Anthropic） | 不常见 |

---

## 九、代码示例

### 基本使用

```python
from deepagents import create_deep_agent
from deepagents.backends.filesystem import FilesystemBackend
from deepagents.middleware.memory import MemoryMiddleware

backend = FilesystemBackend(root_dir="/project")
agent = create_deep_agent(
    memory=["/project/AGENTS.md"],
    backend=backend
)
```

### 持久化 Memory 跨线程（测试用例）

```python
# 线程 1：设置用户偏好
await run_thread(client, assistant_id,
    "I prefer concise, bullet-point style content. Please remember this preference.",
    user_id=USER_ID)

# 线程 2：同一用户，新线程 —— Memory 应该持久化
await run_thread(client, assistant_id,
    "What are my content preferences?",
    user_id=USER_ID)  # 相同 namespace

# 线程 3：不同用户 —— 不应该看到偏好
await run_thread(client, assistant_id,
    "What are my content preferences?",
    user_id="other-user-xyz")  # 不同 namespace
```

### Memory 文件格式

```markdown
# Project Memory

This is the TurboWidget project.

## Key Facts
- Project name: TurboWidget
- Primary language: Python
- Test framework: pytest

## Naming Conventions
All configuration files must use the prefix "config_".
```

### Prompt Caching 集成

```python
if self._add_cache_control and isinstance(request.model, ChatAnthropic):
    # 在最后一个系统消息块添加 ephemeral cache control
    blocks[-1] = {**base, "cache_control": {"type": "ephemeral"}}
```

---

## 十、信息空白与未实现的能力

| 缺失能力 | 说明 |
|---------|------|
| 自动 Memory 总结 | Memory 文件过大时无压缩机制 |
| Memory 搜索索引 | 无全文搜索，Agent 必须读取整个文件 |
| Memory 版本控制 | 无变更历史或恢复机制 |
| Memory 冲突解决 | 多 Agent 并发写同一 Memory 时无冲突处理 |
| 自动 Memory 过期 | 无过期 Memory 的自动清理 |
| Memory 关联度评分 | 全量加载，无算法判断应注入哪些 Memory |
| Memory 访问控制 | 无细粒度权限 |

---

## 十一、优缺点分析

**优点：**
1. **简洁轻量**：Memory 是单纯的 Markdown 文件，易于版本控制和手工编辑
2. **灵活性高**：支持多种后端（State/Store/Filesystem/Composite）
3. **与 Agent 意图对齐**：Agent 通过 `edit_file` 工具能自主管理 Memory
4. **跨线程持久化**：StoreBackend 支持用户级 Memory 共享
5. **隐私保护**：PrivateStateAttr 确保 Memory 不被序列化到检查点
6. **Prompt Caching 协作**：通过 ephemeral 标记优化缓存边界

**缺点：**
1. **无主动加载策略**：系统提示词中包含全部 Memory，可能超过 token 限制
2. **缺乏智能检索**：Agent 需要知道 Memory 文件的确切路径
3. **并发更新问题**：多 Agent 写同一 Memory 文件时可能冲突
4. **无 Memory 分级**：无法区分"全局" vs "用户级" vs "线程级" Memory
