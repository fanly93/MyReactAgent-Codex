# ReactAgent 接口契约（Phase 2 扩展）

**文件**: `myreactagent/agent/react.py`  
**变更类型**: 扩展（不破坏现有 run / run_stream 接口）

---

## 不变接口

```python
def run(self, user_message: str) -> str
def run_stream(self, user_message: str) -> Iterator[str]
```

---

## 新增接口

### arun()

```python
async def arun(self, user_message: str) -> str:
    """异步执行完整 ReAct 循环，返回最终答案字符串。"""
```

**行为等价性**:
- 返回值类型与 `run()` 完全相同（字符串）
- 回调事件类型、触发顺序与 `run()` 完全一致（FR-010）
- 安全兜底（max_iterations）同样适用（宪法 XVII）
- 工具执行通过 `run_in_executor` 包装，不阻塞 event loop

**调用方式**:
```python
result = await agent.arun("你好")
# 或与其他任务并发
results = await asyncio.gather(agent_a.arun(q1), agent_b.arun(q2))
```

---

### arun_stream()

```python
async def arun_stream(self, user_message: str) -> AsyncIterator[str]:
    """异步流式执行，最终答案阶段逐 token yield。"""
```

**行为等价性**:
- 每次 yield 的内容与 `run_stream()` 完全相同（字符串 token）
- 工具调用期间不 yield（spec Q1 澄清）
- 回调事件类型、触发顺序与 `run_stream()` 完全一致（FR-010）

**调用方式**:
```python
async for token in agent.arun_stream("介绍一下自己"):
    print(token, end="", flush=True)
```

---

## 内部辅助接口（非公开）

### _set_system_prompt_temporarily()

```python
from contextlib import contextmanager

@contextmanager
def _set_system_prompt_temporarily(self, new_prompt: str | None):
    """临时替换 system_prompt 和 memory 中的系统消息，退出时恢复。"""
```

**用途**: 仅供 `OrchestratorAgent` 串行模式使用。  
**约束**: 使用 `try/finally` 确保即使执行异常也恢复原始状态。
