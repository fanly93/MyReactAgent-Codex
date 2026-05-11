"""Phase 2 演示共用工具：Agent 工厂、提供商配置、彩色输出。

在 Phase 1 _utils.py 基础上扩展：
  - make_agent_v2(): 优先 OpenAI 兼容路径，Anthropic 改走 litellm 路径
  - make_orch(): 创建 OrchestratorAgent（同步/异步统一入口）
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
import warnings
from pathlib import Path

# 静默 httpx/anyio 在多次 asyncio.run() 间产生的连接清理噪音
warnings.filterwarnings("ignore", message=".*Event loop is closed.*")


def _silent_exception_handler(loop, context):
    """忽略 Event loop is closed / aclose 清理警告，其余交给默认 handler。"""
    exc = context.get("exception")
    if isinstance(exc, RuntimeError) and "Event loop is closed" in str(exc):
        return
    msg = context.get("message", "")
    if "Event loop is closed" in msg:
        return
    loop.default_exception_handler(context)


class _SilentEventLoopPolicy(asyncio.DefaultEventLoopPolicy):
    """覆盖 new_event_loop，自动安装静默 exception handler。"""

    def new_event_loop(self):
        loop = super().new_event_loop()
        loop.set_exception_handler(_silent_exception_handler)
        return loop


# 安装全局策略，影响本进程所有 asyncio.run() 调用
asyncio.set_event_loop_policy(_SilentEventLoopPolicy())

# 确保项目根在 sys.path
_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(_ROOT))

# 复用 Phase 1 工具函数
from demos._utils import (
    load_env,
    header,
    section,
    step,
    ok,
    warn,
    err,
    result,
    timer,
    divider,
    C,
    list_available_providers,
    get_default_provider,
    get_provider_config,
)

from myreactagent import ReactAgent, OrchestratorAgent


# ── Agent 工厂 ────────────────────────────────────────────────────────────────

def make_agent_v2(
    provider_cfg: dict | None = None,
    force_litellm: bool = False,
    **kwargs,
) -> tuple[ReactAgent, dict]:
    """
    Phase 2 Agent 工厂。

    - OpenAI / DeepSeek / DashScope / Gemini：沿用 OpenAI 兼容路径（openai SDK）
    - Anthropic：改走 litellm 路径（model="anthropic/<model>"），而非 Phase 1 原生适配器
    - force_litellm=True：强制所有 provider 走 litellm（model="provider/<model>"）

    返回 (agent, provider_cfg)。
    """
    cfg = provider_cfg or get_default_provider()
    if cfg is None:
        raise RuntimeError("未找到任何有效的 API Key，请检查 demos/.env")

    provider_id = cfg["id"]

    if force_litellm or provider_id == "anthropic":
        # litellm 路径：model 格式为 "anthropic/claude-haiku-4-5"
        litellm_model = f"{provider_id}/{cfg['model']}"
        agent = ReactAgent(
            model=litellm_model,
            api_key=cfg["api_key"],
            **kwargs,
        )
        display_cfg = {**cfg, "litellm": True, "display_model": litellm_model}
    else:
        # OpenAI 兼容路径
        agent = ReactAgent(
            model=cfg["model"],
            base_url=cfg.get("base_url"),
            api_key=cfg["api_key"],
            **kwargs,
        )
        display_cfg = {**cfg, "litellm": False, "display_model": cfg["model"]}

    return agent, display_cfg


def make_orch(
    tasks: list[dict],
    mode: str = "parallel",
    provider_cfg: dict | None = None,
    timeout: float = 60.0,
    **kwargs,
) -> tuple[OrchestratorAgent, dict]:
    """
    创建 OrchestratorAgent，使用与子 Agent 相同的提供商。

    返回 (orchestrator, provider_cfg)。
    """
    cfg = provider_cfg or get_default_provider()
    if cfg is None:
        raise RuntimeError("未找到任何有效的 API Key，请检查 demos/.env")

    provider_id = cfg["id"]
    if provider_id == "anthropic":
        orch_model = f"anthropic/{cfg['model']}"
        orch = OrchestratorAgent(
            tasks=tasks,
            model=orch_model,
            api_key=cfg["api_key"],
            mode=mode,
            timeout=timeout,
            **kwargs,
        )
    else:
        orch = OrchestratorAgent(
            tasks=tasks,
            model=cfg["model"],
            base_url=cfg.get("base_url"),
            api_key=cfg["api_key"],
            mode=mode,
            timeout=timeout,
            **kwargs,
        )
    return orch, cfg


# ── 工具定义（Phase 2 演示用）────────────────────────────────────────────────

from myreactagent import tool, ToolResult, BaseTool


@tool
def calculate(expression: str) -> str:
    """计算 Python 数学表达式，仅支持数字和加减乘除括号。"""
    try:
        allowed = set("0123456789+-*/()., ")
        if not all(c in allowed for c in expression):
            return "错误：含不允许字符"
        return str(eval(expression))  # noqa: S307
    except Exception as e:
        return f"计算错误：{e}"


class WeatherTool(BaseTool):
    """模拟天气查询工具（用于 Orchestrator 演示，不需要真实 API）。"""

    name = "get_weather"
    description = "查询指定城市的今日天气（模拟数据）。"

    @property
    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "城市名"}},
            "required": ["city"],
        }

    def execute(self, args: dict) -> ToolResult:
        city = args.get("city", "未知城市")
        data = {
            "北京": "晴，20°C，西北风 3 级，湿度 40%",
            "上海": "多云，22°C，东南风 2 级，湿度 65%",
            "广州": "阴，26°C，南风 1 级，湿度 80%",
            "深圳": "小雨，24°C，东风 2 级，湿度 85%",
        }
        weather = data.get(city, f"晴，18°C，微风，湿度 50%（{city}模拟数据）")
        return ToolResult(tool_call_id="", success=True, content=weather)


class NewsTool(BaseTool):
    """模拟新闻摘要工具（用于 Orchestrator 演示）。"""

    name = "get_news_summary"
    description = "获取指定主题的今日新闻摘要（模拟数据）。"

    @property
    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {"topic": {"type": "string", "description": "新闻主题"}},
            "required": ["topic"],
        }

    def execute(self, args: dict) -> ToolResult:
        topic = args.get("topic", "科技")
        summaries = {
            "科技": "AI 大模型竞争加剧，多家公司发布新产品；量子计算取得新突破。",
            "经济": "国内GDP增速超预期，消费市场持续回暖；人民币兑美元小幅升值。",
            "体育": "中超联赛第18轮激战，多场焦点大战结束；奥运备战进入冲刺阶段。",
        }
        news = summaries.get(topic, f"今日{topic}领域暂无重大新闻（模拟数据）。")
        return ToolResult(tool_call_id="", success=True, content=news)


# ── 验收结果打印 ──────────────────────────────────────────────────────────────

def assert_sc(sc_id: str, condition: bool, desc: str, detail: str = "") -> bool:
    """打印 SC 验收结果（通过/失败），返回是否通过。"""
    if condition:
        ok(f"【{sc_id} PASS】{desc}")
    else:
        err(f"【{sc_id} FAIL】{desc}")
    if detail:
        print(f"    {C.GRAY}{detail}{C.RESET}")
    return condition
