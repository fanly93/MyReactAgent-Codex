# Feature Specification: LiteLLM 多 Provider 模型后端接入

**Feature Branch**: `002-litellm-multi-provider`  
**Created**: 2026-05-11  
**Status**: Draft  
**Input**: 接入 litellm，将 LLMClient 升级为多 Provider 后端，支持 Anthropic Claude、Google Gemini、Cohere 等非 OpenAI 原生协议模型

---

## 背景

Phase 1 的 LLMClient 仅通过 `base_url` 参数适配兼容 OpenAI 协议的提供商（如 DeepSeek、Qwen）。Anthropic Claude、Google Gemini、Cohere、AWS Bedrock 等主流模型使用各自的原生 API 协议，无法通过 `base_url` 切换。这限制了开发者在构建生产级 Agent 时的模型选择空间，也制约了后续多 Agent 场景中异构模型协作的能力。

---

## User Scenarios & Testing

### User Story 1 — 切换到非 OpenAI 原生模型（Priority: P1）

开发者希望在不修改任何 Agent 业务逻辑的情况下，将 ReAct Agent 的底层模型从 OpenAI GPT 切换到 Anthropic Claude 或 Google Gemini，只需修改 `model` 参数即可。

**Why this priority**: 这是本 feature 的核心价值——以最小代价接入更多模型，是后续多 Agent 异构编排的前提能力。

**Independent Test**: 创建 `ReactAgent(model="anthropic/claude-opus-4-7")`，向其提交含工具调用的问题，验证能够返回正确答案，且 Agent 代码与使用 `gpt-4o-mini` 时完全一致。

**Acceptance Scenarios**:

1. **Given** 开发者已安装 litellm 扩展并配置 `ANTHROPIC_API_KEY`，**When** 创建 `ReactAgent(model="anthropic/claude-opus-4-7")` 并调用 `run("3 加 4 等于多少？")`，**Then** Agent 完成完整 ReAct 循环并返回正确答案，过程中触发的 7 类回调事件与 OpenAI 模型一致
2. **Given** 开发者已安装 litellm 扩展并配置 `GEMINI_API_KEY`，**When** 创建 `ReactAgent(model="gemini/gemini-2.5-flash")` 并调用 `run_stream("请介绍一下自己")`，**Then** 逐 token yield 最终答案，流式行为与 OpenAI 流式接口一致
3. **Given** 开发者使用 `provider/model` 格式指定模型，**When** 工具调用发生时，**Then** 工具参数解析、`on_tool_start`/`on_tool_end` 事件触发、工具结果返回均正常，无需任何 provider 特定处理

---

### User Story 2 — 现有 OpenAI 用户零感知升级（Priority: P1）

使用 OpenAI 模型的现有开发者在框架升级（接入 litellm）后，无需修改任何代码，所有现有单元测试和示例继续正常运行。

**Why this priority**: 向后兼容是基础约束，任何破坏性变更都不可接受。

**Independent Test**: 在未安装 litellm 的干净环境中，运行 `pytest tests/unit/ -v`，所有 91 个测试全部通过。

**Acceptance Scenarios**:

1. **Given** 未安装 litellm 的环境，**When** 创建 `ReactAgent(model="gpt-4o-mini")` 并运行，**Then** 行为与 Phase 1 完全一致，LLMClient 使用 openai SDK，无任何 warning 或行为变化
2. **Given** 已安装 litellm 的环境，**When** 使用不含 `/` 的 model 名称（如 `gpt-4o-mini`、`o3`），**Then** 框架仍选择 openai SDK 后端，不经过 litellm
3. **Given** 现有 `base_url` 用户（如 DeepSeek 兼容部署），**When** 同时传入 `base_url` 和不含 `/` 的 model 名称，**Then** 行为与 Phase 1 完全一致，`base_url` 正常生效

---

### User Story 3 — 依赖缺失时获得明确安装指引（Priority: P2）

当开发者尝试使用 `provider/model` 格式指定模型，但尚未安装 litellm 可选依赖时，立即收到包含具体安装命令的明确错误提示，而非难以理解的 ImportError。

**Why this priority**: 开发体验保障——让第一次遇到此场景的开发者能在 60 秒内解决问题。

**Independent Test**: 在未安装 litellm 的环境中，创建 `ReactAgent(model="anthropic/claude-opus-4-7")`，验证抛出的异常消息中包含 `pip install myreactagent[litellm]`。

**Acceptance Scenarios**:

1. **Given** 未安装 litellm，**When** 创建 `LLMClient(model="anthropic/claude-opus-4-7")`（构造阶段），**Then** 立即抛出 `LiteLLMNotInstalledError`，异常消息包含 `pip install myreactagent[litellm]` 安装指引
2. **Given** 未安装 litellm，**When** 异常被捕获，**Then** 异常类型为 `myreactagent.exceptions.LiteLLMNotInstalledError`（可被调用方精确捕获）
3. **Given** 安装 litellm 后重新运行，**Then** 异常消失，调用正常完成

---

### Edge Cases

- `model` 名称含多个 `/`（如 `azure/openai/gpt-4o`）时，按首个 `/` 判断后端，将完整字符串传给 litellm
- provider 名称合法但 model 不存在时（如 `anthropic/claude-999`），litellm 抛出的异常原样透传，不被框架吞掉
- `api_key` 构造参数与 litellm 后端的交互：`api_key` 参数在 openai 后端作为显式密钥，在 litellm 后端作为 `litellm.completion(api_key=...)` 参数透传，允许不配置环境变量而直接传入密钥
- litellm 的非阻塞流式 chunk 中 `choices` 为空列表时，框架正确跳过，不报错

---

## Requirements

### Functional Requirements

- **FR-001**: 框架 MUST 支持通过 `provider/model` 格式的 model 名称（如 `anthropic/claude-opus-4-7`、`gemini/gemini-2.5-flash`）调用对应 provider，且调用方式与 OpenAI 模型完全一致
- **FR-002**: model 名称不含 `/` 时，框架 MUST 继续使用 openai SDK 后端，行为与 Phase 1 完全等价（向后兼容）
- **FR-003**: litellm MUST 声明为可选依赖，核心包（无扩展安装）在未安装 litellm 的环境中 MUST 仍可正常工作（仅支持 OpenAI 格式模型）
- **FR-004**: 传入 `provider/model` 格式但 litellm 未安装时，框架 MUST 在 `LLMClient.__init__()` 构造阶段即抛出 `LiteLLMNotInstalledError`（fail fast），异常消息 MUST 包含完整的 pip 安装命令
- **FR-005**: LLMClient 的非流式接口（`chat()`）和流式接口（`chat_stream()`）的函数签名 MUST 保持不变，`ReactAgent` 及所有调用方无需任何修改。*注：返回类型注解从 `ChatCompletion` 扩展为 `Any`（duck typing）属向上兼容变更，不破坏现有调用方，不计为破坏性接口变更。*
- **FR-006**: litellm 后端返回的工具调用（tool_calls）响应格式 MUST 与 openai SDK 等价，使 `ReactAgent` 的工具执行流程无需任何 provider 特定分支
- **FR-007**: litellm 后端的流式响应 MUST 以与 openai SDK 等价的 chunk 格式返回，使 `run_stream()` 的 delta 累积逻辑无需任何 provider 特定分支
- **FR-008**: 框架 MUST 为新增的 litellm 后端路径提供独立的单元测试（mock litellm），测试覆盖正常调用、工具调用响应、流式响应、`LiteLLMNotInstalledError` 四个场景

### Key Entities

- **LLMClient**：框架 LLM 调用层的唯一入口，新增后端路由逻辑，对外接口不变
- **LiteLLMNotInstalledError**：新增的专用异常类型，调用方可精确捕获，消息包含安装指引
- **后端路由规则**：model 名称是否含 `/` 作为唯一判断依据，无需额外配置

---

## Success Criteria

### Measurable Outcomes

- **SC-001**: 配置有效 API Key 后，`ReactAgent(model="anthropic/claude-opus-4-7")` 完成含工具调用的完整 ReAct 循环并返回正确答案（集成测试，`RUN_INTEGRATION_TESTS=1` 门控）
- **SC-002**: 未安装 litellm 的干净环境中，`pytest tests/unit/ -v` 全部 **100** 个测试通过（91 个原有测试 + 9 个新增 litellm 路径测试），耗时不超过 Phase 1 基线的 110%
- **SC-003**: 传入 `provider/model` 格式但未安装 litellm 时，`LLMClient` 构造即抛出 `LiteLLMNotInstalledError`（无需等到 `chat()` 调用），消息中包含可直接复制执行的安装命令
- **SC-004**: 对同一 provider（如 Anthropic）分别调用非流式 `chat()` 和流式 `chat_stream()`，最终答案文本内容一致（集成测试验证）
- **SC-005**: 现有 Phase 1 的所有示例（`examples/01_basic_tool_use.py`）在已安装 litellm 的环境中仍正常运行，无任何行为变化

---

## Assumptions

- litellm 对 openai SDK 返回对象格式具有足够的兼容性，`ChatCompletion` 和 `ChatCompletionChunk` 的关键字段（`choices[0].message.content`、`choices[0].message.tool_calls`、`choices[0].delta`、`finish_reason`）与 openai SDK 一致，无需框架层适配
- `api_key` 构造参数在 litellm 后端作为 `litellm.completion(api_key=...)` 透传，允许不配置环境变量而显式传入密钥；各 provider 的环境变量（如 `ANTHROPIC_API_KEY`、`GEMINI_API_KEY`）作为 fallback，`api_key` 参数优先
- Phase 2 的异步接口（`achat()`、`achat_stream()`）将在 Phase 2 任务中基于本 spec 扩展；本 spec 仅覆盖同步接口
- model 名称中是否含 `/` 是充分且唯一的后端判断条件，不需要维护 provider 白名单
- litellm 版本要求 >= 1.0，与现有 openai SDK 无版本冲突

---

## Clarifications

### Session 2026-05-11

- Q: `api_key` 构造参数在 litellm 后端如何处理？→ A: 转发（透传给 `litellm.completion(api_key=...)`），允许不依赖环境变量而直接传入密钥，与 openai 后端行为对称
- Q: `LiteLLMNotInstalledError` 触发时机：构造时（fail fast）还是调用时（lazy）？→ A: 构造时检测，`LLMClient.__init__()` 阶段即抛出异常，不等到 `chat()` 调用
