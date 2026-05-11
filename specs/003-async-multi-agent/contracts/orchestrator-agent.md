# OrchestratorAgent 接口契约

**文件**: `myreactagent/agent/orchestrator.py`（新建）  
**变更类型**: 新增

---

## 构造函数

```python
class OrchestratorAgent:
    def __init__(
        self,
        tasks: list[dict],           # [{"agent": ReactAgent, "task": str}]
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        system_prompt: str | None = None,
        mode: Literal["parallel", "serial"] = "parallel",
        timeout: float = 60.0,
        callbacks: list[BaseCallbackHandler] | None = None,
        _depth: int = 0,             # 内部嵌套深度（不供用户设置）
        max_depth: int = 3,
    ) -> None:
```

**验证约束**:
- `tasks` 非空（空列表时构造成功，但 `run()` 会得到 AllSubAgentsFailed）
- 每个 task 字典 MUST 包含 `"agent"` 和 `"task"` 键
- `_depth >= max_depth` 时抛出 `OrchestratorDepthError`（嵌套限制）

---

## 公共接口

### run()

```python
def run(self, summary_prompt: str) -> str:
    """同步执行多 Agent 任务编排，返回汇总后的最终答案字符串。"""
```

**行为**:
- 在同步上下文中通过 `asyncio.run()` 包装异步执行
- 子 Agent 全部失败时抛出 `AllSubAgentsFailed`
- `summary_prompt` 是传递给汇总 LLM 的指令（如："综合以上子任务结果回答用户问题"）

**示例**:
```python
orchestrator = OrchestratorAgent(
    tasks=[
        {"agent": agent_a, "task": "查询北京今日天气"},
        {"agent": agent_b, "task": "查询AAPL今日股价"},
    ]
)
answer = orchestrator.run("综合天气和股价信息给出投资建议")
```

---

### run_stream()

```python
def run_stream(self, summary_prompt: str) -> Iterator[str]:
    """同步流式执行，子 Agent 阶段阻塞，汇总 LLM 阶段逐 token yield。"""
```

**行为**:
- 子 Agent 执行阶段：**不** yield 任何 token（阻塞等待所有子 Agent 完成）
- 汇总 LLM 阶段：逐 token yield
- 首个 token 在子 Agent 全部完成后、汇总 LLM 完整返回前到达调用方（SC-008）
- 子 Agent 全部失败时同样抛出 `AllSubAgentsFailed`

**示例**:
```python
for token in orchestrator.run_stream("综合以上信息作答"):
    print(token, end="", flush=True)
```

---

## 异常

| 异常 | 触发条件 |
|------|---------|
| `AllSubAgentsFailed` | 所有子 Agent 均执行失败（异常或超时） |
| `OrchestratorDepthError` | 嵌套深度超过 `max_depth` |
| `ValueError` | `tasks` 中缺少 `"agent"` 或 `"task"` 键 |

---

## SubTaskResult 契约

```python
class SubTaskResult(BaseModel):
    agent_id: str
    task: str
    output: str | None      # success=True 时有值
    success: bool
    error: str | None       # success=False 时有值
```

**汇总上下文格式**（传入汇总 LLM 时构建）:
```
子任务 1（成功）: {task}
结果: {output}

子任务 2（失败）: {task}
错误: {error}
```
