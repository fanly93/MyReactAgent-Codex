# Research: LiteLLM 多 Provider 模型后端接入

**Feature**: 002-litellm-multi-provider  
**Date**: 2026-05-11  
**Status**: Complete

---

## 一、litellm 与 openai SDK 的对象兼容性

### 决策
ReactAgent 无需任何适配层，可直接消费 litellm 返回的响应对象。

### 依据
litellm 将所有 provider 的响应标准化为 OpenAI 兼容格式：

**非流式响应（`litellm.completion()`）**：
- 返回 `ModelResponse`，包含 `choices[0].message.content`、`choices[0].message.tool_calls`、`choices[0].finish_reason`
- `tool_calls[i]` 包含 `id`、`function.name`、`function.arguments` ——与 openai SDK 字段名完全一致
- `ReactAgent.run()` 的所有字段访问路径均有效

**流式响应（`litellm.completion(stream=True)`）**：
- 返回 `CustomStreamWrapper`，其 chunk 结构与 openai `ChatCompletionChunk` 鸭子类型兼容
- `choices[0].delta.content`、`choices[0].delta.tool_calls`、`choices[0].finish_reason` 均存在
- 工具调用 delta 包含 `index` 字段——`ReactAgent.run_stream()` 的累积逻辑无需修改

### 备选方案（已排除）
- **方案 A：框架层适配器（Adapter Pattern）**：在 LLMClient 内将 litellm 返回对象转换为 openai 类型。排除原因：增加不必要的转换代码，而鸭子类型已足够。
- **方案 B：Protocol 类型定义**：定义 `LLMResponse` Protocol 供两个后端共同满足。排除原因：Phase 1.5 范围内过度设计，Phase 2 引入 async 时再评估。

---

## 二、后端路由策略

### 决策
在 `LLMClient.__init__()` 时根据 model 名称是否含 `/` 确定 `self._use_litellm: bool`，一次决定，全程不变。

### 依据
- 构造时决定：行为可预期，避免每次调用的条件判断
- `/` 作为唯一判断条件：litellm 文档明确要求非 OpenAI provider 使用 `provider/model` 格式；OpenAI 原生模型名称中不含 `/`（`gpt-4o-mini`、`o1`、`o3` 等）
- 多 `/` 情况（如 `azure/openai/gpt-4o`）：首个 `/` 出现即触发 litellm 路径，完整字符串传给 litellm，与 litellm 的 Azure 模型命名规范一致

### 备选方案（已排除）
- **每次调用时判断**：额外开销，行为不够清晰
- **provider 白名单**：维护成本高，litellm 新增 provider 时需同步更新框架

---

## 三、Lazy Import 策略

### 决策
litellm 仅在私有调用方法（`_chat_via_litellm`、`_stream_via_litellm`）内部 `import litellm`，不在模块顶层导入。

### 依据
- 保证 `import myreactagent` 在未安装 litellm 时不产生 `ImportError`
- 首次调用时的 import 成本可忽略（Python 模块缓存机制，后续调用直接命中 `sys.modules`）
- `LiteLLMNotInstalledError` 在 import 失败时立即抛出，错误出现在调用点而非 import 点，更易定位

### 备选方案（已排除）
- **顶层条件导入（`try: import litellm except ImportError: litellm = None`）**：模块级副作用，不够显式（违反宪法原则 III）
- **独立的 `litellm_client.py` 模块**：增加文件数量，而改动范围仅限 `client.py` 内部

---

## 四、重试配置

### 决策
litellm 后端使用 `num_retries=3` 参数，与 openai SDK 的 `max_retries=3` 语义等价。

### 依据
```python
# openai SDK（现有）
openai.OpenAI(max_retries=3)

# litellm 等价
litellm.completion(..., num_retries=3)
```

litellm 的 `num_retries` 对 `RateLimitError`、`APITimeoutError`、`APIConnectionError` 自动重试，覆盖宪法原则 IX 的 Phase 1 豁免条件。

---

## 五、异常类型设计

### 决策
新建 `myreactagent/exceptions.py`，定义 `LiteLLMNotInstalledError(ImportError)`。

### 依据
- 继承 `ImportError`：语义准确（本质是缺少可选依赖），且调用方可同时捕获 `ImportError` 或精确捕获 `LiteLLMNotInstalledError`
- 独立文件：异常类型与 `llm/client.py` 解耦，Phase 2+ 可扩展其他框架级异常（如 `ContextOverflowError`）
- 异常消息模板：`"litellm is required for '{model}'. Install it with: pip install myreactagent[litellm]"`

---

## 六、返回类型注解

### 决策
`chat()` 返回类型改为 `Any`，`chat_stream()` 返回类型改为 `Iterator[Any]`，并在 docstring 中注明鸭子类型约定。

### 依据
- litellm 返回 `ModelResponse`（非 `openai.types.chat.ChatCompletion`），类型注解严格意义上不匹配
- 运行时不受影响（Python 不强制返回类型），但静态分析工具会报告类型错误
- Phase 2 引入 Protocol 或 Union 类型时统一解决；Phase 1.5 以 `Any` + docstring 为权宜之计

### 备选方案（已排除）
- **保留 openai 类型注解**：mypy 会报告类型不匹配，误导维护者
- **立即定义 LLMResponse Protocol**：Phase 1.5 范围外的过度设计

---

## 七、`api_key` 参数的处理

### 决策
`api_key` 构造参数仅用于 openai 后端，litellm 后端忽略此参数（各 provider 从环境变量读取密钥）。

### 依据
- litellm 的密钥管理通过环境变量（`ANTHROPIC_API_KEY`、`GEMINI_API_KEY` 等）完成，与 openai 的 `api_key` 参数不兼容
- 显式优于隐式（宪法原则 III）：不将 `api_key` 静默传给 litellm，避免混淆
- 文档中明确说明此约定，防止用户困惑
