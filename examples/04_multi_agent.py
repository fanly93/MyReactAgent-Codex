"""Phase 2 完成标志之二：演示 OrchestratorAgent 并行和串行模式。

运行方式:
    python examples/04_multi_agent.py

需要环境变量:
    OPENAI_API_KEY=<your-key>
"""
from myreactagent import ReactAgent
from myreactagent.agent.orchestrator import OrchestratorAgent
from myreactagent.tools.base import BaseTool
from myreactagent.schemas.tools import ToolResult


class WeatherTool(BaseTool):
    name = "get_weather"
    description = "获取指定城市的天气信息"

    @property
    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "城市名"}},
            "required": ["city"],
        }

    def execute(self, args: dict) -> ToolResult:
        city = args["city"]
        return ToolResult(
            tool_call_id="", success=True,
            content=f"{city}：晴，25°C，湿度 60%"
        )


class StockTool(BaseTool):
    name = "get_stock"
    description = "获取股票当前价格"

    @property
    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {"symbol": {"type": "string", "description": "股票代码"}},
            "required": ["symbol"],
        }

    def execute(self, args: dict) -> ToolResult:
        symbol = args["symbol"]
        return ToolResult(
            tool_call_id="", success=True,
            content=f"{symbol}：$150.00（+1.2%）"
        )


def demo_parallel():
    """场景四：OrchestratorAgent 并行模式。"""
    print("\n" + "=" * 55)
    print("场景四：OrchestratorAgent 并行模式")
    print("=" * 55)

    agent_weather = ReactAgent(
        tools=[WeatherTool()],
        model="gpt-4o-mini",
        system_prompt="你是天气助手，使用 get_weather 工具查询天气。",
    )
    agent_stock = ReactAgent(
        tools=[StockTool()],
        model="gpt-4o-mini",
        system_prompt="你是股票助手，使用 get_stock 工具查询股价。",
    )

    orchestrator = OrchestratorAgent(
        tasks=[
            {"agent": agent_weather, "task": "查询北京今日天气"},
            {"agent": agent_stock, "task": "查询 AAPL 今日股价"},
        ],
        model="gpt-4o-mini",
        mode="parallel",
    )

    print("\n非流式汇总：")
    answer = orchestrator.run("综合天气和股价信息，用100字给出今日投资简报")
    print(answer)

    print("\n流式汇总：")
    for token in orchestrator.run_stream("综合天气和股价信息，用50字给出今日简报"):
        print(token, end="", flush=True)
    print()


def demo_serial():
    """场景五：OrchestratorAgent 串行模式（任务依赖）。"""
    print("\n" + "=" * 55)
    print("场景五：OrchestratorAgent 串行模式（任务依赖）")
    print("=" * 55)

    agent_analyst = ReactAgent(
        model="gpt-4o-mini",
        system_prompt="你是数据分析师，用50字分析给定数据。",
    )
    agent_writer = ReactAgent(
        model="gpt-4o-mini",
        system_prompt="你是报告撰写员，基于分析结果用100字写执行摘要。",
    )

    orchestrator = OrchestratorAgent(
        tasks=[
            {"agent": agent_analyst, "task": "分析：2024年Q4 销售额同比增长 15%，客户留存率 85%"},
            {"agent": agent_writer, "task": "基于前述分析结果，撰写季度执行摘要"},
        ],
        mode="serial",
        model="gpt-4o-mini",
    )

    answer = orchestrator.run("生成完整的季度报告摘要")
    print("\n报告内容：")
    print(answer)


if __name__ == "__main__":
    demo_parallel()
    demo_serial()
    print("\n✅ Phase 2 US2 验收通过：OrchestratorAgent 并行/串行模式均正常运行")
