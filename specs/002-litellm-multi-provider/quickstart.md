# Quickstart: 多 Provider 模型接入

**Feature**: 002-litellm-multi-provider

---

## 安装

```bash
# 基础安装（仅 OpenAI 及兼容 provider）
pip install myreactagent

# 含多 provider 支持
pip install myreactagent[litellm]
```

---

## 场景 1：切换到 Anthropic Claude（最常见）

```python
import os
from myreactagent import ReactAgent, tool

# 设置 Anthropic API Key
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-..."

@tool
def calculator(a: int, b: int, op: str) -> int:
    """执行简单的算术运算。op 为 'add'、'sub'、'mul'、'div' 之一。"""
    if op == "add": return a + b
    if op == "sub": return a - b
    if op == "mul": return a * b
    if op == "div": return a // b
    raise ValueError(f"Unknown op: {op}")

# 仅需修改 model 参数，其余代码完全不变
agent = ReactAgent(
    tools=[calculator],
    model="anthropic/claude-opus-4-7",
    system_prompt="你是一个数学助手。",
)

result = agent.run("计算 (15 + 3) × 4 等于多少？")
print(result)
```

---

## 场景 2：切换到 Google Gemini

```python
import os
from myreactagent import ReactAgent

os.environ["GEMINI_API_KEY"] = "AIza..."

agent = ReactAgent(model="gemini/gemini-2.5-flash")
result = agent.run("用中文介绍一下量子计算。")
print(result)
```

---

## 场景 3：流式输出 + Anthropic

```python
import os
from myreactagent import ReactAgent

os.environ["ANTHROPIC_API_KEY"] = "sk-ant-..."

agent = ReactAgent(model="anthropic/claude-opus-4-7")

print("回答：", end="", flush=True)
for token in agent.run_stream("解释什么是 ReAct Agent 框架？"):
    print(token, end="", flush=True)
print()
```

---

## 场景 4：现有 OpenAI 代码零修改

```python
# Phase 1 的代码，完全不需要修改
from myreactagent import ReactAgent

agent = ReactAgent(model="gpt-4o-mini")  # 无 "/" → 走原 openai SDK
result = agent.run("你好！")
print(result)
```

---

## 场景 5：未安装 litellm 时的错误处理

```python
from myreactagent import ReactAgent
from myreactagent.exceptions import LiteLLMNotInstalledError

agent = ReactAgent(model="anthropic/claude-opus-4-7")

try:
    result = agent.run("你好")
except LiteLLMNotInstalledError as e:
    print(f"缺少依赖：{e}")
    # 输出: litellm is required for 'anthropic/claude-opus-4-7'.
    #       Install it with: pip install myreactagent[litellm]
```

---

## 场景 6：多 Agent 异构模型协作（Phase 2 预告）

```python
# Phase 2 中将支持不同 Agent 使用不同 provider
orchestrator = ReactAgent(model="anthropic/claude-opus-4-7")  # 主 Agent
sub_agent = ReactAgent(model="gemini/gemini-2.5-flash")       # 子 Agent

# 当前（Phase 1.5）：各自独立调用
result1 = orchestrator.run("分析问题")
result2 = sub_agent.run("执行子任务")
```

---

## 支持的 Provider（通过 litellm）

| Provider | 前缀示例 | API Key 环境变量 |
|----------|---------|----------------|
| Anthropic Claude | `anthropic/claude-opus-4-7` | `ANTHROPIC_API_KEY` |
| Google Gemini | `gemini/gemini-2.5-flash` | `GEMINI_API_KEY` |
| Cohere | `cohere/command-r-plus` | `COHERE_API_KEY` |
| Azure OpenAI | `azure/gpt-4o` | `AZURE_API_KEY` |
| AWS Bedrock | `bedrock/anthropic.claude-v2` | AWS 凭证 |
| Mistral | `mistral/mistral-large-latest` | `MISTRAL_API_KEY` |

更多 provider 参见 [litellm 文档](https://docs.litellm.ai/docs/providers)。
