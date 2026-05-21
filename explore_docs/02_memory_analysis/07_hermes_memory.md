# hermes-agent 框架 Memory 系统深度源码分析

## 1. 框架定位与 Memory 设计哲学

### 设计目标
hermes-agent 的 Memory 系统采用**插件化、分层次**的架构，核心设计理念：

1. **单一外部提供者原则**：最多只允许一个非内置的外部 Memory Provider 运行，防止工具 schema 膨胀和后端冲突
2. **最佳努力基础设施**：Memory 提供者故障不应阻断 Agent 运行，所有涉及 Memory 的调用都被包装在 try/except 中
3. **会话隔离**：支持多会话并发运行，每个 Provider 可对会话进行独立作用域管理
4. **即插即用的生态**：通过标准 ABC 接口（MemoryProvider）允许社区贡献各种后端实现

### 核心文件
- `agent/memory_provider.py` — MemoryProvider 抽象基类（ABC）
- `agent/memory_manager.py` — 全局编排器，整合所有提供者
- `agent/context_compressor.py` — 上下文压缩引擎，与 Memory 系统协作
- `agent/model_metadata.py` — Token 计数和模型上下文长度检测
- `run_agent.py` — 主循环中 Memory 的注入和生命周期管理

---

## 2. 双层记忆架构

### 层级设计

```
┌─────────────────────────────────────────┐
│      短期记忆（Current Context）        │
│  - 当前对话消息（messages[]）           │
│  - 当前 session_id 的上下文             │
│  - 在内存中，随 context 压缩而变化      │
└────────────┬──────────────────────────┘
             │
    on_turn_start() / prefetch_all()
    sync_all() / queue_prefetch_all()
             │
┌────────────▼──────────────────────────┐
│   长期记忆（Persistent Backend）      │
│  - Honcho: AI-native memory bank       │
│  - Hindsight: 本地 SQLite 存储        │
│  - Mem0: 向量化记忆框架                │
│  - 自定义后端（MongoDB, PG等）        │
└────────────────────────────────────────┘
```

### 流程时序

1. **Turn Start**：`on_turn_start()` — 通知 Provider 新一轮开始
2. **Prefetch**：`prefetch_all()` — 在 API 调用前，一次性获取相关上下文
3. **Tool Execution**：Tool 执行期间缓存 prefetch 结果，避免频繁调用
4. **Turn End**：`sync_all() + queue_prefetch_all()` — 持久化当前交换，队列化下一轮预取
5. **Session Lifecycle**：`on_session_end()` 时汇总提取见解

---

## 3. MemoryProvider ABC 接口规范

### 核心抽象定义

```python
class MemoryProvider(ABC):
    """Abstract base class for memory providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Short identifier: 'builtin', 'honcho', 'hindsight', etc."""

    # ── 强制实现的方法 ────────────────────────────

    @abstractmethod
    def is_available(self) -> bool:
        """检查 Provider 是否可用（有凭证、依赖安装）。
        
        必须快速返回，不可进行网络调用。
        在 Agent 初始化时调用，决定是否激活 Provider。
        """

    @abstractmethod
    def initialize(self, session_id: str, **kwargs) -> None:
        """为一个 session 初始化 Provider。
        
        可创建资源（表、连接）、启动后台线程等。
        kwargs 包含：
          - hermes_home (str): 活跃的 HERMES_HOME 路径
          - platform (str): 'cli', 'telegram', 'discord', 'cron' 等
          - agent_context (str): 'primary', 'subagent', 'cron', 'flush'
          - agent_identity (str): 如 'coder' (profile 名)
          - user_id (str): 网关用户 ID
          - session_title (str): 会话标题（可用于 Honcho 作用域）
        """

    @abstractmethod
    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """返回该 Provider 暴露的工具 schema 列表。
        
        格式遵循 OpenAI function calling：
        {
            "name": "...",
            "description": "...",
            "parameters": {...}
        }
        
        无工具则返回 []。
        """

    # ── 可选实现的方法 ────────────────────────────

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """在 API 调用前回忆相关上下文。
        
        - 应快速返回（预取应在后台线程中完成）
        - 返回格式化的文本或空字符串
        - MemoryManager 会将结果包装到 <memory-context> 标记中
        """
        return ""

    def queue_prefetch(self, query: str, *, session_id: str = "") -> None:
        """队列一个后台预取，结果在下一轮 prefetch() 时被消费。
        
        用于异步、非阻塞的回忆准备。
        """

    def sync_turn(self, user_content: str, assistant_content: str, *, 
                  session_id: str = "") -> None:
        """持久化已完成的一轮交换。
        
        应非阻塞（后台队列处理）。
        """

    def handle_tool_call(self, tool_name: str, args: Dict[str, Any], 
                        **kwargs) -> str:
        """处理该 Provider 定义的工具调用。
        
        返回 JSON 字符串结果。
        """
        raise NotImplementedError(...)

    # ── 生命周期钩子 ────────────────────────────

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        """每轮开始时调用。用于轮计数、作用域管理、周期维护。"""

    def on_session_end(self, messages: List[Dict[str, Any]]) -> None:
        """会话结束时调用。用于事实提取、总结等。"""

    def on_session_switch(self, new_session_id: str, *,
                         parent_session_id: str = "",
                         reset: bool = False, **kwargs) -> None:
        """会话 ID 切换时调用（/resume, /branch, /reset, 上下文压缩）。
        
        Provider 应更新任何缓存的按会话状态。
        reset=True 时应刷新累积的轮数缓冲。
        """

    def on_pre_compress(self, messages: List[Dict[str, Any]]) -> str:
        """上下文压缩前调用。
        
        可从要被压缩的消息中提取见解，返回文本供压缩器保留。
        """
        return ""

    def on_memory_write(self, action: str, target: str, content: str,
                       metadata: Optional[Dict[str, Any]] = None) -> None:
        """内置内存工具写入时调用。
        
        允许外部 Provider 镜像内置内存写入到其后端。
        """

    def on_delegation(self, task: str, result: str, *,
                     child_session_id: str = "", **kwargs) -> None:
        """子 Agent 完成时调用（父端观察）。"""

    def shutdown(self) -> None:
        """清理关闭——刷新队列、关闭连接。"""
```

---

## 4. MemoryManager 实现详解

### 4.1 注册与编排

**关键代码**（来自 `memory_manager.py`，第 190-248 行）：

```python
class MemoryManager:
    """Orchestrates the built-in provider plus at most one external provider.

    The builtin provider is always first. Only one non-builtin (external)
    provider is allowed.  Failures in one provider never block the other.
    """

    def __init__(self) -> None:
        self._providers: List[MemoryProvider] = []
        self._tool_to_provider: Dict[str, MemoryProvider] = {}
        self._has_external: bool = False  # True once a non-builtin provider is added

    def add_provider(self, provider: MemoryProvider) -> None:
        """Register a memory provider.

        Built-in provider (name ``"builtin"``) is always accepted.
        Only **one** external (non-builtin) provider is allowed — a second
        attempt is rejected with a warning.
        """
        is_builtin = provider.name == "builtin"

        if not is_builtin:
            if self._has_external:
                existing = next(
                    (p.name for p in self._providers if p.name != "builtin"), "unknown"
                )
                logger.warning(
                    "Rejected memory provider '%s' — external provider '%s' is "
                    "already registered. Only one external memory provider is "
                    "allowed at a time.",
                    provider.name, existing,
                )
                return
            self._has_external = True

        self._providers.append(provider)

        # Index tool names → provider for routing
        for schema in provider.get_tool_schemas():
            tool_name = schema.get("name", "")
            if tool_name and tool_name not in self._tool_to_provider:
                self._tool_to_provider[tool_name] = provider
```

**关键点**：
- 维护 `_providers[]` 列表保持执行顺序（内置优先）
- `_tool_to_provider` 映射使得工具调用能快速路由到对应 Provider
- 外部 Provider 数量严格控制为 0 或 1

### 4.2 prefetch_all() 实现

**代码**（第 285-302 行）：

```python
def prefetch_all(self, query: str, *, session_id: str = "") -> str:
    """Collect prefetch context from all providers.

    Returns merged context text labeled by provider. Empty providers
    are skipped. Failures in one provider don't block others.
    """
    parts = []
    for provider in self._providers:
        try:
            result = provider.prefetch(query, session_id=session_id)
            if result and result.strip():
                parts.append(result)
        except Exception as e:
            logger.debug(
                "Memory provider '%s' prefetch failed (non-fatal): %s",
                provider.name, e,
            )
    return "\n\n".join(parts)
```

**使用场景**（来自 `run_agent.py`，第 11130-11150 行）：

```python
# Must happen BEFORE prefetch_all() so providers know which turn it is
# and can gate context/dialectic refresh via contextCadence/dialecticCadence.
if self._memory_manager:
    try:
        _turn_msg = original_user_message if isinstance(original_user_message, str) else ""
        self._memory_manager.on_turn_start(self._user_turn_count, _turn_msg)
    except Exception:
        pass

# External memory provider: prefetch once before the tool loop.
# Reuse the cached result on every iteration to avoid re-calling
# prefetch_all() on each tool call (10 tool calls = 10x latency + cost).
_ext_prefetch_cache = ""
if self._memory_manager:
    try:
        _query = original_user_message if isinstance(original_user_message, str) else ""
        _ext_prefetch_cache = self._memory_manager.prefetch_all(_query) or ""
    except Exception:
        pass

# 此后 prefetch 结果在整个 tool 循环中被缓存和复用
```

**关键优化**：
- 仅在工具循环开始调用一次 `prefetch_all()`，不在每个工具调用时重复
- 避免了 10 次工具调用 × 10 倍延迟的组合开销

### 4.3 sync_all() 和 queue_prefetch_all()

**代码**（第 317-313 行）：

```python
def sync_all(self, user_content: str, assistant_content: str, 
             *, session_id: str = "") -> None:
    """Sync a completed turn to all providers."""
    for provider in self._providers:
        try:
            provider.sync_turn(user_content, assistant_content, session_id=session_id)
        except Exception as e:
            logger.warning(
                "Memory provider '%s' sync_turn failed: %s",
                provider.name, e,
            )

def queue_prefetch_all(self, query: str, *, session_id: str = "") -> None:
    """Queue background prefetch on all providers for the next turn."""
    for provider in self._providers:
        try:
            provider.queue_prefetch(query, session_id=session_id)
        except Exception as e:
            logger.debug(
                "Memory provider '%s' queue_prefetch failed (non-fatal): %s",
                provider.name, e,
            )
```

**调用位置**（来自 `run_agent.py`，第 4943-4957 行）：

```python
def _sync_memory(self, original_user_message: str, final_response: str, 
                interrupted: bool):
    """Persist the final turn and queue the next prefetch.
    
    The external memory backend gets both ``sync_all`` (to
    persist the exchange) and ``queue_prefetch_all`` (to start
    warming context for the next turn) in one shot.
    """
    if interrupted:
        return
    if not (self._memory_manager and final_response and original_user_message):
        return
    try:
        self._memory_manager.sync_all(
            original_user_message, final_response,
            session_id=self.session_id or "",
        )
        self._memory_manager.queue_prefetch_all(
            original_user_message,
            session_id=self.session_id or "",
        )
    except Exception:
        pass
```

**关键点**：
- 中断的轮（interrupted=True）不持久化，防止不完整的中间状态污染 Memory
- 预取队列在当前轮结束后立即启动，为下一轮热身

---

## 5. Memory 工具实现

### 5.1 内置 memory 工具

**代码**（来自 `run_agent.py`，第 9708-9735 行）：

```python
elif function_name == "memory":
    target = function_args.get("target", "memory")
    from tools.memory_tool import memory_tool as _memory_tool
    result = _memory_tool(
        action=function_args.get("action"),
        target=target,
        content=function_args.get("content"),
        old_text=function_args.get("old_text"),
        store=self._memory_store,
    )
    # Bridge: notify external memory provider of built-in memory writes
    if self._memory_manager and function_args.get("action") in ("add", "replace"):
        try:
            self._memory_manager.on_memory_write(
                function_args.get("action", ""),
                target,
                function_args.get("content", ""),
                metadata=self._build_memory_write_metadata(
                    task_id=effective_task_id,
                    tool_call_id=tool_call_id,
                ),
            )
        except Exception:
            pass
    return result

elif self._memory_manager and self._memory_manager.has_tool(function_name):
    # 路由到外部 Provider 工具（如 honcho 的 honcho_search、honcho_store）
    return self._memory_manager.handle_tool_call(function_name, function_args)
```

**工具 Schema 样例**（来自 `toolsets.py` 或 Provider 实现）：

典型的内置 memory 工具定义：
- `name: "memory"`
- `action: "add" | "replace" | "remove"`
- `target: "memory" | "user"`
- `content: str`
- `old_text: str` (for "replace")

### 5.2 Provider 特定工具示例

**来自 Honcho Plugin**（`plugins/memory/honcho/__init__.py`）：

Honcho Provider 暴露的工具：
- `honcho_recall` — 回忆相关记忆
- `honcho_save` — 保存新事实
- `honcho_retrieve` — 按 ID 获取
- `honcho_delete` — 删除事实

**来自 Supermemory Plugin**（`plugins/memory/supermemory/__init__.py`）：

```python
SUPERMEMORY_TOOLS = {
    "name": "supermemory_search",
    "description": "Search supermemory for relevant context",
    # ...
}

def handle_tool_call(self, tool_name: str, args: Dict[str, Any], **kwargs) -> str:
    if tool_name == "supermemory_search":
        # search logic
    if tool_name == "supermemory_forget":
        # delete logic
    # ...
```

---

## 6. PreFlight 上下文压缩机制

### 6.1 Token 估算（model_metadata.py）

**Token 估算核心函数**：

```python
def estimate_messages_tokens_rough(messages: List[Dict]) -> int:
    """Rough token estimate for message list.
    
    粗略估计：假设平均每个字符 ≈ 0.25 tokens（4 字符/token）
    以及每条消息的角色和元数据开销。
    """
    # 实现细节（从 model_metadata.py 或 context_compressor.py）：
    # - 遍历消息列表
    # - 计算内容长度
    # - 对图像部分额外计算 _IMAGE_TOKEN_ESTIMATE 成本
    # - 累加 tool_calls 参数长度
```

**常量定义**（来自 `context_compressor.py`，第 54-75 行）：

```python
# Minimum tokens for the summary output
_MIN_SUMMARY_TOKENS = 2000
# Proportion of compressed content to allocate for summary
_SUMMARY_RATIO = 0.20
# Absolute ceiling for summary tokens
_SUMMARY_TOKENS_CEILING = 12_000

# Chars per token rough estimate
_CHARS_PER_TOKEN = 4
# Flat token cost per attached image
_IMAGE_TOKEN_ESTIMATE = 1600
```

### 6.2 触发阈值设计

**阈值计算**（来自 `context_compressor.py`，第 367-376 行）：

```python
def update_model(self, model: str, context_length: int, ...):
    """Update model info after a model switch."""
    self.context_length = context_length
    self.threshold_tokens = max(
        int(context_length * self.threshold_percent),  # 通常 50%
        MINIMUM_CONTEXT_LENGTH,  # 64K 的下限
    )
    # 衍生 token 预算：相对于阈值的 20%
    target_tokens = int(self.threshold_tokens * self.summary_target_ratio)
    self.tail_token_budget = target_tokens
    self.max_summary_tokens = min(
        int(context_length * 0.05), _SUMMARY_TOKENS_CEILING,
    )
```

**触发检查**（第 468-488 行）：

```python
def should_compress(self, prompt_tokens: int = None) -> bool:
    """Check if context exceeds the compression threshold.

    Includes anti-thrashing protection: if the last two compressions
    each saved less than 10%, skip compression to avoid infinite loops.
    """
    tokens = prompt_tokens if prompt_tokens is not None else self.last_prompt_tokens
    if tokens < self.threshold_tokens:
        return False
    
    # 反抖振保护：连续两次压缩效率 < 10% 则跳过
    if self._ineffective_compression_count >= 2:
        logger.warning(
            "Compression skipped — last %d compressions saved <10%% each. "
            "Consider /new to start a fresh session...",
            self._ineffective_compression_count,
        )
        return False
    return True
```

### 6.3 压缩循环逻辑与保护策略

**核心压缩流程**（第 1278-1480 行，compress() 方法）：

```
PHASE 1: 工具结果剪枝（无 LLM 调用）
  └─ _prune_old_tool_results()
     - 去重：相同文件的多次读取→保留最新一份
     - 摘要：旧工具结果→简洁一行总结（e.g., "[terminal] exit 0, 47 lines"）
     - 截断：巨大的 tool_call 参数 JSON

PHASE 2: 边界确定
  ├─ 保护头部消息：protect_first_n（通常 3 条，包含 system prompt）
  ├─ _align_boundary_forward()：跳过孤立工具结果，确保干净边界
  └─ _find_tail_cut_by_tokens()：从末尾向后累积 tokens，直到达到 tail_token_budget

PHASE 3: 生成结构化摘要
  └─ _generate_summary(turns_to_summarize)
     - 序列化消息（截断长内容）
     - 清洁敏感数据（redact_sensitive_text）
     - LLM 调用（结构化模板）
     - 迭代更新（若上一轮已有摘要，合并增量）

PHASE 4: 组装压缩消息列表
  ├─ 保留头部消息
  ├─ 插入摘要（或合并到尾部首条）
  └─ 保留尾部消息

PHASE 5: 工具调用 / 结果完整性修复
  └─ _sanitize_tool_pairs()
     - 移除孤立的 tool result（对应的 assistant tool_call 已被移除）
     - 为孤立的 tool_call 插入 stub result
```

**保护机制**（来自第 1139-1257 行）：

```python
def _find_tail_cut_by_tokens(self, messages, head_end, token_budget=None) -> int:
    """Walk backward from the end, accumulating tokens.
    
    关键不变性：
    1. 硬最小值：总是保护至少 3 条尾部消息
    2. 软上限：token_budget * 1.5（允许超包含以避免在巨大消息中切割）
    3. 工具组完整性：不在 tool_call / tool_result 中间切割
    4. 用户消息锚点：最新用户消息必须在尾部（防止活跃任务丢失）
    """

def _ensure_last_user_message_in_tail(self, messages, cut_idx, head_end):
    """Guarantee the most recent user message is in the protected tail.
    
    Fix for #10896：如果最新用户消息被压缩了，压缩器会把它记入
    "Pending User Asks"，但 SUMMARY_PREFIX 告诉模型只响应摘要之后的
    消息——任务会无声地消失。
    """
```

**反抖振逻辑**（第 1461-1477 行）：

```python
# Anti-thrashing: track compression effectiveness
savings_pct = (saved_estimate / display_tokens * 100) if display_tokens > 0 else 0
self._last_compression_savings_pct = savings_pct

if savings_pct < 10:
    self._ineffective_compression_count += 1
else:
    self._ineffective_compression_count = 0

if self._ineffective_compression_count >= 2:
    # 跳过下一次压缩尝试
```

---

## 7. context_compressor.py 完整分析

### 7.1 摘要生成提示词工程

**摘要器序言**（第 759-771 行）：

```python
_summarizer_preamble = (
    "You are a summarization agent creating a context checkpoint. "
    "Treat the conversation turns below as source material for a "
    "compact record of prior work. "
    "Produce only the structured summary; do not add a greeting, "
    "preamble, or prefix. "
    "Write the summary in the same language the user was using in the "
    "conversation — do not translate or switch to English. "
    "NEVER include API keys, tokens, passwords, secrets, credentials, "
    "or connection strings in the summary — replace any that appear "
    "with [REDACTED]."
)
```

**结构化模板（第 774-831 行）**：

```
## Active Task
[THE SINGLE MOST IMPORTANT FIELD. 复述用户的最新请求——逐字引用。
如果多个任务中仅部分完成，仅列出未完成的。
"User asked: '...refactor the auth module...'"
如无未完成任务，写 "None."]

## Goal
[用户想要达成的总体目标]

## Constraints & Preferences
[用户偏好、代码风格、约束、重要决策]

## Completed Actions
[具体动作的编号列表 — 包含工具、目标、结果
格式：N. ACTION target — outcome [tool: name]]

## Active State
[当前工作状态：工作目录、分支、修改文件、测试状态等]

## In Progress
[正在进行的工作]

## Blocked
[阻塞者、错误、未解决的问题]

## Key Decisions
[重要技术决策及其原因]

## Resolved Questions
[用户已提出且已回答的问题及答案]

## Pending User Asks
[用户提出但尚未满足的请求]

## Relevant Files
[读、修改或创建的文件]

## Remaining Work
[剩余要做的工作（作为上下文，非指令）]

## Critical Context
[具体值、错误信息、配置详情（NEVER 包含凭证）]
```

**迭代更新路径**（第 833-847 行）：

```python
if self._previous_summary:
    # 迭代更新：保留现有信息，添加新进展
    prompt = f"""{_summarizer_preamble}

You are updating a context compaction summary. A previous compaction produced 
the summary below. New conversation turns have occurred since then.

PREVIOUS SUMMARY:
{self._previous_summary}

NEW TURNS TO INCORPORATE:
{content_to_summarize}

Update using exact structure. PRESERVE all relevant info. ADD new completed 
actions (continue numbering). Move "In Progress" → "Completed" when done.
Move answered questions → "Resolved Questions". Update "Active Task" to 
reflect user's most recent unfulfilled request.
"""
```

**故障处理与回退**（第 869-994 行）：

```python
try:
    call_kwargs = {
        "task": "compression",
        "main_runtime": {
            "model": self.model,
            "provider": self.provider,
            "base_url": self.base_url,
            "api_key": self.api_key,
        },
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": int(summary_budget * 1.3),
    }
    if self.summary_model:
        call_kwargs["model"] = self.summary_model
    response = call_llm(**call_kwargs)
    # ... 处理响应，通过 redact_sensitive_text() 再次清洁
    self._previous_summary = summary
    return self._with_summary_prefix(summary)

except RuntimeError:
    # 无 Provider 配置——长冷却期
    self._summary_failure_cooldown_until = time.monotonic() + _SUMMARY_FAILURE_COOLDOWN_SECONDS
    return None

except Exception as e:
    # 摘要模型失败？尝试回退到主模型
    if (self.summary_model and self.summary_model != self.model 
        and not getattr(self, "_summary_model_fallen_back", False)):
        self._summary_model_fallen_back = True
        logging.warning("Summary model '%s' unavailable (%s). Falling back...", 
                       self.summary_model, e)
        self.summary_model = ""  # 清空强制使用主模型
        return self._generate_summary(turns_to_summarize, focus_topic=focus_topic)  # 重试
    # ...
```

### 7.2 消息序列化与敏感数据清洁

**代码**（第 672-725 行）：

```python
def _serialize_for_summary(self, turns: List[Dict[str, Any]]) -> str:
    """Serialize conversation turns into labeled text.

    All content is redacted before serialization to prevent secrets
    from leaking into summary sent to auxiliary model.
    """
    parts = []
    for msg in turns:
        role = msg.get("role", "unknown")
        content = redact_sensitive_text(msg.get("content") or "")

        # Tool results: keep enough content
        if role == "tool":
            tool_id = msg.get("tool_call_id", "")
            if len(content) > self._CONTENT_MAX:  # 6000 chars
                content = (content[:self._CONTENT_HEAD]  # 4000 chars
                          + "\n...[truncated]...\n" 
                          + content[-self._CONTENT_TAIL:])  # 1500 chars
            parts.append(f"[TOOL RESULT {tool_id}]: {content}")
            continue

        # Assistant messages: include tool call names AND arguments
        if role == "assistant":
            if len(content) > self._CONTENT_MAX:
                content = content[:self._CONTENT_HEAD] + "..." + content[-self._CONTENT_TAIL:]
            tool_calls = msg.get("tool_calls", [])
            if tool_calls:
                tc_parts = []
                for tc in tool_calls:
                    fn = tc.get("function", {})
                    name = fn.get("name", "?")
                    args = redact_sensitive_text(fn.get("arguments", ""))
                    if len(args) > self._TOOL_ARGS_MAX:  # 1500 chars
                        args = args[:self._TOOL_ARGS_HEAD] + "..."  # 1200 chars
                    tc_parts.append(f"  {name}({args})")
                content += "\n[Tool calls:\n" + "\n".join(tc_parts) + "\n]"
            parts.append(f"[ASSISTANT]: {content}")
            continue

        # User 和其他角色
        if len(content) > self._CONTENT_MAX:
            content = content[:self._CONTENT_HEAD] + "..." + content[-self._CONTENT_TAIL:]
        parts.append(f"[{role.upper()}]: {content}")

    return "\n\n".join(parts)
```

---

## 8. Memory 注入时机（run_agent.py）

### 8.1 初始化与系统提示注入

**代码**（第 1759-1838 行）：

```python
self._memory_manager = None
if not skip_memory:
    try:
        _mem_provider_name = mem_config.get("provider", "") if mem_config else ""
        
        if _mem_provider_name:
            from agent.memory_manager import MemoryManager as _MemoryManager
            from plugins.memory import load_memory_provider as _load_mem
            self._memory_manager = _MemoryManager()
            _mp = _load_mem(_mem_provider_name)  # 加载 Provider
            
            if _mp and _mp.is_available():
                self._memory_manager.add_provider(_mp)
                # 初始化 Provider
                _init_kwargs = {
                    "session_id": self.session_id,
                    "platform": platform or "cli",
                    "hermes_home": str(get_hermes_home()),
                    "agent_context": "primary",
                    # ... 其他元数据
                }
                self._memory_manager.initialize_all(**_init_kwargs)
    except Exception as _mpe:
        logger.warning("Memory provider plugin init failed: %s", _mpe)
        self._memory_manager = None

# 将 Provider 工具 schema 注入到工具表面
if self._memory_manager and self.tools is not None:
    _existing_tool_names = {
        t.get("function", {}).get("name")
        for t in self.tools
        if isinstance(t, dict)
    }
    for _schema in self._memory_manager.get_all_tool_schemas():
        _tname = _schema.get("name", "")
        if _tname and _tname in _existing_tool_names:
            continue  # 已通过插件路径注册
        _wrapped = {"type": "function", "function": _schema}
        self.tools.append(_wrapped)
```

### 8.2 系统提示块构建

**代码**（来自 `run_agent.py` 的系统提示组装部分，第 5214-5216 行）：

```python
if self._memory_manager:
    try:
        _ext_mem_block = self._memory_manager.build_system_prompt()
        # 添加到 prompt_parts，成为系统提示的一部分
```

**MemoryManager 的 build_system_prompt()**（第 264-281 行）：

```python
def build_system_prompt(self) -> str:
    """Collect system prompt blocks from all providers.

    Returns combined text, or empty string if no providers contribute.
    Each non-empty block is labeled with the provider name.
    """
    blocks = []
    for provider in self._providers:
        try:
            block = provider.system_prompt_block()
            if block and block.strip():
                blocks.append(block)
        except Exception as e:
            logger.warning(
                "Memory provider '%s' system_prompt_block() failed: %s",
                provider.name, e,
            )
    return "\n\n".join(blocks)
```

### 8.3 Prefetch 调用的精确时机

**代码**（第 11130-11150 行）：

```
┌─────────────────────────────────────────────┐
│ user_message 到达                            │
│ ↓                                            │
│ on_turn_start()                             │
│ （通知 Provider 新轮开始，turn_number++）   │
│ ↓                                            │
│ prefetch_all(original_user_message)         │
│ （一次性获取相关上下文，缓存在内存）        │
│ ↓                                            │
│ while tool_loop:                            │
│   - 构建 api_messages（包含 prefetch 结果） │
│   - 调用 LLM API                           │
│   - 如果需要工具，执行工具                  │
│ ↓                                            │
│ 工具循环结束，得到 final_response           │
│ ↓                                            │
│ sync_all(user_msg, final_response)          │
│ queue_prefetch_all(user_msg) ← 异步热身     │
│ ↓                                            │
│ _ext_prefetch_cache 已过期，等待下一轮      │
└─────────────────────────────────────────────┘
```

**内存上下文块的包装**（来自 `memory_manager.py`，第 173-187 行）：

```python
def build_memory_context_block(raw_context: str) -> str:
    """Wrap prefetched memory in a fenced block with system note."""
    if not raw_context or not raw_context.strip():
        return ""
    clean = sanitize_context(raw_context)
    if clean != raw_context:
        logger.warning("memory provider returned pre-wrapped context; stripped")
    return (
        "<memory-context>\n"
        "[System note: The following is recalled memory context, "
        "NOT new user input. Treat as authoritative reference data — "
        "this is the agent's persistent memory and should inform all responses.]\n\n"
        f"{clean}\n"
        "</memory-context>"
    )
```

---

## 9. 持久化方案与后端支持

### 9.1 支持的后端

hermes-agent 通过 `plugins/memory/` 目录提供以下实现：

| Provider | 后端类型 | 特点 |
|----------|--------|------|
| `builtin` | 内存 + 文件 | MEMORY.md / USER.md，本地存储 |
| `honcho` | SaaS API | AI-native 内存库，Dialectic 推理 |
| `hindsight` | SQLite | 本地向量化存储，无依赖 |
| `mem0` | 多后端支持 | 通用 Memory 框架 |
| `holographic` | 自定义 KB | 事实存储，结构化查询 |
| `supermemory` | 云托管 | 社区维护，向量搜索 |
| `byterover` | 自定义 | 开源贡献 |
| `retaindb` | 向量 DB | 向量嵌入支持 |
| `openviking` | 开源 | 双向同步接口 |

### 9.2 后端初始化示例（Honcho）

**代码**（来自 `plugins/memory/honcho/__init__.py`）：

```python
class HonchoMemoryProvider(MemoryProvider):
    @property
    def name(self) -> str:
        return "honcho"
    
    def is_available(self) -> bool:
        # 检查 HONCHO_API_KEY 或配置
        # 检查 honcho-py 是否安装
        return ...
    
    def initialize(self, session_id: str, **kwargs):
        # 从 env 读取 API 密钥
        api_key = os.getenv("HONCHO_API_KEY")
        # 建立 Honcho 客户端
        self.client = Honcho(api_key=api_key)
        # 获取或创建用户（user_id 来自 kwargs）
        self.user = self.client.get_or_create_user(
            user_id=kwargs.get("user_id", session_id)
        )
        # 获取或创建会话
        self.session = self.client.get_or_create_session(
            user=self.user,
            session_name=kwargs.get("session_title", session_id)
        )
    
    def prefetch(self, query: str, *, session_id: str = ""):
        # 在后台线程中（queue_prefetch 启动）或同步回忆
        memories = self.client.session.recall(session=self.session, query=query)
        return "\n".join(m.content for m in memories)
    
    def sync_turn(self, user_content: str, assistant_content: str, **kwargs):
        # 在后台队列中（非阻塞）
        self._queue_write(user_content, assistant_content)
```

---

## 10. 代码示例与关键片段

### 示例 1：完整的 Memory 初始化和使用流程

```python
# 在 AIAgent 初始化期间

# Step 1: 创建 MemoryManager 并加载 Provider
memory_mgr = MemoryManager()
provider = load_memory_provider("honcho")  # 从 plugins 加载

if provider and provider.is_available():
    memory_mgr.add_provider(provider)
    
    # Step 2: 初始化 Provider
    memory_mgr.initialize_all(
        session_id="conv-20250511-xyz",
        platform="cli",
        user_id="user@example.com",
        agent_identity="coder"
    )

# Step 3: 注入系统提示块
system_prompt = base_system_prompt
if memory_mgr:
    mem_block = memory_mgr.build_system_prompt()
    system_prompt += "\n\n" + mem_block

# Step 4: 在工具循环前一次性预取
messages = [{"role": "system", "content": system_prompt}]
_ext_mem_context = ""
if memory_mgr:
    _ext_mem_context = memory_mgr.prefetch_all(
        query="用户想要什么？",
        session_id="conv-20250511-xyz"
    )

# Step 5: 构建 API 消息（包含记忆上下文）
if _ext_mem_context:
    mem_block = build_memory_context_block(_ext_mem_context)
    if user_message_idx >= 0:
        # 插入到用户消息前或作为单独消息
        messages[user_message_idx]["content"] = mem_block + "\n\n" + user_text

# Step 6: 工具循环结束后，持久化并热身下一轮
final_response = "我已完成任务..."
if memory_mgr:
    memory_mgr.sync_all(
        user_content=original_user_message,
        assistant_content=final_response,
        session_id="conv-20250511-xyz"
    )
    memory_mgr.queue_prefetch_all(
        original_user_message,
        session_id="conv-20250511-xyz"
    )

# Step 7: 清理
if memory_mgr:
    memory_mgr.shutdown_all()
```

### 示例 2：上下文压缩与 Memory 协作

```python
# 在决定是否压缩时
compressor = ContextCompressor(
    model="claude-opus-4.6",
    threshold_percent=0.50,  # 50% 上下文限制
    protect_first_n=3,
    protect_last_n=20,
    summary_target_ratio=0.20,
)

current_tokens = 180_000  # 当前用量
if compressor.should_compress(prompt_tokens=current_tokens):
    # Step 1: 通知 Memory Provider 压缩前
    if memory_mgr:
        pre_compress_insights = memory_mgr.on_pre_compress(messages)
    
    # Step 2: 执行压缩
    compressed_messages = compressor.compress(messages, current_tokens=current_tokens)
    
    # Step 3: 处理 Provider 见解
    # 压缩器会在摘要生成提示中包含 on_pre_compress 返回的文本
    
    # Step 4: 通知 Provider 会话 ID 已旋转（如果适用）
    if memory_mgr and new_session_id != old_session_id:
        memory_mgr.on_session_switch(
            new_session_id=new_session_id,
            parent_session_id=old_session_id,
            reset=False,  # 继续之前的逻辑会话
        )
    
    messages = compressed_messages
```

### 示例 3：工具调用与外部 Memory Provider 集成

```python
# 在处理工具调用时
function_name = "honcho_search"
function_args = {"query": "JWT 认证实现", "count": 5}

if memory_mgr and memory_mgr.has_tool(function_name):
    # Provider 暴露的工具 — 路由到 Provider
    result = memory_mgr.handle_tool_call(function_name, function_args)
    # result 是 JSON 字符串
    messages.append({
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": result
    })

elif function_name == "memory":
    # 内置 memory 工具
    result = memory_tool(
        action="add",
        target="memory",
        content="认证采用 JWT，token 有效期 24 小时",
        store=agent._memory_store
    )
    # 通知外部 Provider 这个写入
    if memory_mgr:
        memory_mgr.on_memory_write(
            action="add",
            target="memory",
            content="认证采用 JWT...",
            metadata={
                "session_id": session_id,
                "tool_name": "memory",
                "tool_call_id": tool_call_id,
            }
        )
    messages.append({
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": result
    })
```

### 示例 4：Token 预估与压缩触发

```python
# 在 API 调用后检查是否需要压缩
def check_and_compress_if_needed(messages, response_usage):
    compressor = agent._context_engine  # ContextCompressor 实例
    
    # 更新最后的 token 使用
    compressor.update_from_response(response_usage)  # prompt_tokens, completion_tokens
    
    # 检查是否超过阈值
    prompt_tokens = response_usage.get("prompt_tokens", 0)
    if compressor.should_compress(prompt_tokens=prompt_tokens):
        logger.info(
            f"Context compression triggered: {prompt_tokens} tokens >= "
            f"{compressor.threshold_tokens} threshold"
        )
        
        # 执行压缩
        compressed = compressor.compress(
            messages,
            current_tokens=prompt_tokens,
            focus_topic=None  # 或 user 通过 /compress <topic> 指定
        )
        
        # 监控压缩有效性
        savings = compressor._last_compression_savings_pct
        logger.info(f"Compression saved {savings:.1f}% of tokens")
        
        if savings < 10 and compressor._ineffective_compression_count >= 2:
            logger.warning("Compression ineffective, future compressions may be skipped")
        
        return compressed
    return messages
```

### 示例 5：流式响应时的 Memory Context 清理

```python
# 在流式返回 LLM 响应时，需要清洁 memory-context 标记
from agent.memory_manager import StreamingContextScrubber

scrubber = StreamingContextScrubber()

for chunk in response.iter_text():  # 流式分块
    visible = scrubber.feed(chunk)
    if visible:
        emit_to_ui(visible)
    # 如果 chunk 包含 <memory-context>...，scrubber 会丢弃
    # 避免用户看到内部记忆标记

# 流结束
trailing = scrubber.flush()
if trailing:
    emit_to_ui(trailing)
```

---

## 11. 优缺点分析

### 11.1 hermes-agent Memory 系统的独特优势

| 优势 | 说明 |
|------|------|
| **插件化架构** | 零侵入式集成多个后端，无需修改核心逻辑 |
| **最佳努力设计** | Provider 故障被隔离（try/except），不影响 Agent 运行 |
| **双层分层** | 短期（内存中）和长期（持久化）的清晰分离 |
| **PreFlight 优化** | Prefetch 仅在循环前调用一次，避免工具调用倍增延迟 |
| **智能上下文压缩** | 结构化摘要、迭代更新、反抖振保护 |
| **会话隔离** | 支持并发多会话，Provider 可独立作用域管理 |
| **Provider 生命周期管理** | 初始化、会话切换、关闭等完整钩子 |
| **内存写入镜像** | 外部 Provider 可观察内置内存工具的写入 |
| **Token 精细控制** | 尾部消息保护采用 Token 预算而非固定消息数 |
| **敏感数据清洁** | 自动 redact 凭证和密钥在摘要中 |

### 11.2 设计约束与不足之处

| 不足 | 原因 | 建议 |
|------|------|------|
| **单一外部 Provider** | 防止工具 schema 冲突和后端混乱 | 若需多个后端，应在 Provider 内部编排（如 Mem0 的多适配器） |
| **Prefetch 延迟** | 某些 Provider（如 Honcho）网络往返不可避免 | 使用 `queue_prefetch` 为下一轮热身，当前轮 prefetch 结果可能陈旧 |
| **摘要生成成本** | LLM 调用用于摘要（费用、延迟） | 可配置摘要模型为廉价模型或本地化方案 |
| **反抖振阈值固定** | 连续两次压缩效率 < 10% 即跳过 | 对于某些高度重复的工作流可能过早放弃 |
| **工具 schema 加载时机** | Tools 列表在 Agent 初始化时固定 | 动态会话中切换 Provider 需要重新初始化 |
| **Provider 间缺少协调** | 内置 provider 和外部 provider 无直接通信 | 若需协议，需在 Agent 层编排 |
| **Queue Prefetch 可视性** | queue_prefetch_all 是异步的，下一轮是否真的预热了不保证 | 高延迟网络可能导致仍需同步等待 |

### 11.3 与其他 Agent 框架的对比

**LangChain / LlamaIndex**
- hermes 更激进的 Memory 最小化（仅一个外部 provider）
- hermes 的压缩器更成熟（迭代摘要、token 预算尾部保护）
- 两者都支持向量化存储，但 hermes 提供了结构化摘要模板

**Anthropic Claude API Agents**
- hermes 的 Memory 完全独立，不依赖 Claude API
- hermes 支持更多 Provider 多样性（Honcho、Mem0 等）
- Claude API 可能在未来推出原生 Memory 支持

**OpenAI Assistants**
- hermes 提供更灵活的会话管理和 Provider 切换
- OpenAI Assistants 绑定特定后端（Vector Store）
- hermes 的 Memory 工具更丰富（显式 remember/search/forget 操作）

---

## 总结

hermes-agent 的 Memory 系统是一套**设计成熟、工程健全**的框架：

1. **核心竞争力**：MemoryProvider ABC 接口的简洁性与可扩展性
2. **生产级可靠性**：隔离式错误处理、反抖振保护、敏感数据清洁
3. **性能优化**：Prefetch 缓存避免倍增延迟，Token 精细化控制压缩
4. **社区生态**：8+ 个成熟 Provider 实现，展示了接口的有效性

对于构建长链对话、多工具协作的 Agent 系统，hermes-agent 的 Memory 设计提供了值得参考的架构范例。
