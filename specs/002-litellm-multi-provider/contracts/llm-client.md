# LLMClient 多后端契约

**Feature**: 002-litellm-multi-provider  
**Date**: 2026-05-11  
**Status**: STABLE（同步接口） / RESERVED（异步接口，Phase 2）

---

## §1. 模型命名规范（STABLE）

LLMClient 通过 model 名称格式自动选择后端，无需额外配置：

| 格式 | 示例 | 后端 | 安装要求 |
|------|------|------|---------|
| 不含 `/` | `gpt-4o-mini`、`o3`、`gpt-4-turbo` | openai SDK | 仅核心包 |
| `provider/model` | `anthropic/claude-opus-4-7` | litellm | `pip install myreactagent[litellm]` |
| `provider/model` | `gemini/gemini-2.5-flash` | litellm | 同上 |
| `provider/model` | `cohere/command-r-plus` | litellm | 同上 |
| `provider/model` | `azure/gpt-4o` | litellm | 同上 |

**多级路径**：含多个 `/`（如 `azure/openai/gpt-4o`）时，按首个 `/` 判断为 litellm 路径，完整字符串传给 litellm。

---

## §2. LLMClient 公共接口（STABLE）

### 构造函数

```python
LLMClient(
    model: str | None = None,      # 默认: OPENAI_MODEL 环境变量 或 "gpt-4o-mini"
    base_url: str | None = None,   # 仅 openai 后端有效；litellm 后端忽略
    api_key: str | None = None,    # openai 后端：显式密钥；litellm 后端：透传给 litellm.completion(api_key=...)
)
```

**参数说明**：

| 参数 | openai 后端 | litellm 后端 |
|------|-------------|-------------|
| `model` | 不含 `/` 的 OpenAI 模型名 | `provider/model` 格式字符串 |
| `base_url` | 覆盖 endpoint（如 DeepSeek） | **忽略** |
| `api_key` | 显式 API Key，优先于环境变量 | **透传**给 `litellm.completion(api_key=...)`，优先于各 provider 环境变量 |

### `chat()` — 非流式调用（STABLE）

```python
def chat(
    self,
    messages: list[Message],
    tools: list[dict] | None = None,
) -> Any  # 鸭子类型：openai ChatCompletion 或 litellm ModelResponse，字段结构一致
```

**契约**：
- 返回对象满足：`response.choices[0].message.content`、`response.choices[0].message.tool_calls`、`response.choices[0].finish_reason`
- `finish_reason` 值域：`"stop"` | `"tool_calls"` | `"length"` | `None`
- 工具调用时 `tool_calls` 为列表，每项含 `id`、`function.name`、`function.arguments`（JSON 字符串）
- 非工具调用时 `tool_calls` 为 `None`

### `chat_stream()` — 流式调用（STABLE）

```python
def chat_stream(
    self,
    messages: list[Message],
    tools: list[dict] | None = None,
) -> Iterator[Any]  # 鸭子类型：openai ChatCompletionChunk 或 litellm 流式 chunk
```

**契约**：
- 每个 chunk 满足：`chunk.choices[0].delta.content`（可为 `None`）、`chunk.choices[0].delta.tool_calls`（可为 `None`）、`chunk.choices[0].finish_reason`
- 工具调用流式 delta：`tc_delta.index`（int）、`tc_delta.id`（可为 `None`）、`tc_delta.function.name`（可为 `None`）、`tc_delta.function.arguments`（字符串片段）
- 流结束时最后一个 chunk 的 `finish_reason` 为 `"stop"` 或 `"tool_calls"`

---

## §3. 异常契约（STABLE）

### LiteLLMNotInstalledError

**位置**: `myreactagent.exceptions.LiteLLMNotInstalledError`  
**继承**: `ImportError`  
**触发条件**: model 名称含 `/`（litellm 路径）但 litellm 未安装  
**触发时机**: `LLMClient.__init__()` 构造阶段（fail fast，不等到 `chat()` 调用）

```python
from myreactagent.exceptions import LiteLLMNotInstalledError

try:
    result = agent.run("...")
except LiteLLMNotInstalledError as e:
    print(e)  # "litellm is required for 'anthropic/claude-opus-4-7'. 
              #  Install it with: pip install myreactagent[litellm]"
```

**异常消息格式**：
```
litellm is required for '{model}'. Install it with: pip install myreactagent[litellm]
```

---

## §4. Provider 环境变量（STABLE）

litellm 后端通过标准环境变量读取各 provider 的 API Key：

| Provider | 环境变量 | model 前缀示例 |
|----------|---------|--------------|
| Anthropic | `ANTHROPIC_API_KEY` | `anthropic/` |
| Google Gemini | `GEMINI_API_KEY` | `gemini/` |
| Cohere | `COHERE_API_KEY` | `cohere/` |
| Azure OpenAI | `AZURE_API_KEY` + `AZURE_API_BASE` | `azure/` |
| AWS Bedrock | `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` | `bedrock/` |

完整 provider 列表参见 litellm 官方文档。

---

## §5. 安装方式（STABLE）

```bash
# 仅 OpenAI 及 OpenAI 兼容 provider（默认）
pip install myreactagent

# 含 litellm 多 provider 支持
pip install myreactagent[litellm]

# 含开发工具
pip install myreactagent[dev]

# 完整安装
pip install myreactagent[litellm,dev]
```

---

## §6. Phase 2 预留（RESERVED）

以下接口为 Phase 2 占位，Phase 1.5 不实现：

```python
# RESERVED - Phase 2
async def achat(self, messages, tools=None) -> Any: ...
async def achat_stream(self, messages, tools=None) -> AsyncIterator[Any]: ...
```

litellm 提供等价的 `litellm.acompletion()` 接口，Phase 2 实现时直接使用。
