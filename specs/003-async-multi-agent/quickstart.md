# Phase 2 快速入门场景

**功能**: 流式响应 + 多 Agent 编排  
**依赖**: Phase 1.5 已完成（litellm 多 Provider 支持）

---

## 场景一：同步流式输出

对应 `examples/03_streaming_agent.py`（Phase 2 完成标志）

```python
from myreactagent import ReactAgent
from myreactagent.tools.base import BaseTool
from myreactagent.schemas.tools import ToolResult

# 1. 定义工具（可选）
class SearchTool(BaseTool):
    name = "search"
    description = "搜索信息"
    
    def run(self, query: str) -> ToolResult:
        return ToolResult(tool_call_id="", success=True, content=f"搜索结果: {query}")

# 2. 创建 Agent
agent = ReactAgent(
    tools=[SearchTool()],
    model="gpt-4o-mini",
    system_prompt="你是一个助手。"
)

# 3. 同步流式输出
for token in agent.run_stream("用50字介绍Python"):
    print(token, end="", flush=True)
print()  # 换行

# ✓ 验证：第一个 token 在模型完整返回前即到达，所有 token 拼接等于完整答案
```

---

## 场景二：异步流式输出

```python
import asyncio
from myreactagent import ReactAgent

agent = ReactAgent(model="gpt-4o-mini")

async def main():
    # arun() — 异步非流式
    result = await agent.arun("1 + 2 等于多少")
    print(result)  # "3"
    
    # arun_stream() — 异步流式
    async for token in agent.arun_stream("介绍一下自己"):
        print(token, end="", flush=True)
    print()

asyncio.run(main())
```

---

## 场景三：并发多个异步任务（asyncio.gather）

```python
import asyncio
from myreactagent import ReactAgent

# 每个 Agent 独立实例（宪法 XII 隔离要求）
agent_a = ReactAgent(model="gpt-4o-mini")
agent_b = ReactAgent(model="gpt-4o-mini")

async def main():
    # 并发执行，总耗时接近最慢的那个（而非两者之和）
    result_a, result_b = await asyncio.gather(
        agent_a.arun("什么是机器学习？"),
        agent_b.arun("什么是深度学习？"),
    )
    print(result_a)
    print(result_b)

asyncio.run(main())
```

---

## 场景四：OrchestratorAgent 并行模式

对应 `examples/04_multi_agent.py`（Phase 2 完成标志）

```python
from myreactagent import ReactAgent
from myreactagent.agent.orchestrator import OrchestratorAgent
from myreactagent.tools.base import BaseTool
from myreactagent.schemas.tools import ToolResult

class WeatherTool(BaseTool):
    name = "get_weather"
    description = "获取指定城市的天气"
    def run(self, city: str) -> ToolResult:
        return ToolResult(tool_call_id="", success=True, content=f"{city}: 晴，25°C")

class StockTool(BaseTool):
    name = "get_stock"
    description = "获取股票价格"
    def run(self, symbol: str) -> ToolResult:
        return ToolResult(tool_call_id="", success=True, content=f"{symbol}: $150.00")

# 各子 Agent 使用独立的工具集（体现状态隔离）
agent_weather = ReactAgent(tools=[WeatherTool()], model="gpt-4o-mini")
agent_stock = ReactAgent(tools=[StockTool()], model="gpt-4o-mini")

orchestrator = OrchestratorAgent(
    tasks=[
        {"agent": agent_weather, "task": "查询北京今日天气"},
        {"agent": agent_stock, "task": "查询 AAPL 今日股价"},
    ],
    model="gpt-4o-mini",
    mode="parallel",  # 默认
)

# 同步非流式
answer = orchestrator.run("综合天气和股价信息，用100字给出今日简报")
print(answer)

# 同步流式
for token in orchestrator.run_stream("综合天气和股价信息，用100字给出今日简报"):
    print(token, end="", flush=True)
print()
```

---

## 场景五：OrchestratorAgent 串行模式（任务依赖）

```python
from myreactagent import ReactAgent
from myreactagent.agent.orchestrator import OrchestratorAgent

# 任务 B 需要任务 A 的结果
agent_a = ReactAgent(model="gpt-4o-mini", system_prompt="你是数据分析师。")
agent_b = ReactAgent(model="gpt-4o-mini", system_prompt="你是报告撰写员。")

orchestrator = OrchestratorAgent(
    tasks=[
        {"agent": agent_a, "task": "分析2024年Q4销售数据趋势"},
        {"agent": agent_b, "task": "基于分析结果撰写执行摘要"},  # B 自动获取 A 的结果
    ],
    mode="serial",
    model="gpt-4o-mini",
)

answer = orchestrator.run("生成完整的季度报告")
print(answer)
# B 执行时其 system_prompt 会临时追加：
# "\n\n## 前置任务结果\n{A 的输出...}"
# 执行完成后恢复原始 system_prompt
```

---

## 场景六：子 Agent 失败处理

```python
from myreactagent import ReactAgent
from myreactagent.agent.orchestrator import OrchestratorAgent
from myreactagent.exceptions import AllSubAgentsFailed

agent_a = ReactAgent(model="gpt-4o-mini")  # 正常 agent
agent_b = ReactAgent(model="gpt-4o-mini")  # 假设 agent_b 工具会抛出异常

orchestrator = OrchestratorAgent(
    tasks=[
        {"agent": agent_a, "task": "简单问题：1+1=?"},
        {"agent": agent_b, "task": "调用会失败的工具"},
    ],
    mode="parallel",
)

try:
    answer = orchestrator.run("汇总以上信息")
    print(answer)  # agent_b 失败不影响 agent_a，汇总答案会说明失败情况
except AllSubAgentsFailed as e:
    print(f"全部子 Agent 失败: {e.errors}")
```

---

## 验证清单（Phase 2 完成标志）

- [ ] `examples/03_streaming_agent.py` 在终端实时逐字显示回答
- [ ] `examples/04_multi_agent.py` 展示 2 个子 Agent 并行输出综合答案
- [ ] `pytest tests/ -v` 全部通过（含新增 Phase 2 单元测试）
- [ ] `run_stream()` 首 token 在模型完整返回前到达（可通过计时日志验证）
- [ ] 并行模式总耗时 ≤ 最慢子 Agent 耗时 × 1.5（SC-003）
