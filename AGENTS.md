# MyReactAgent — 项目说明

## Codex 迁移说明

本仓库是从 Claude Code 工作区迁移到 Codex 后继续开发的项目副本。Codex 后续工作以本文件作为项目级规则入口。

- `.specify/` 和 `specs/` 是 Speckit 规格资产，必须保留并持续维护。
- `.agents/skills/speckit-*` 是迁移后的 Codex Speckit 技能入口，用于继续执行规格驱动开发流程。
- `.claude/` 和 `CLAUDE.md` 是历史遗留的 Claude Code 配置与上下文，迁移阶段保留作参考，不作为 Codex 执行入口。
- `reference_projects/` 仅用于阅读参考，不纳入版本管理，不直接复制框架实现。
- 当前远端仍指向旧仓库，创建新 GitHub 仓库并确认 URL 前禁止推送。

---

## 语言规范

**所有回答和文档必须使用中文。** 禁止使用英文、韩文、日文或其他语言回答用户问题。代码中的变量名、函数名、注释遵循以下规则：
- 变量名、函数名、类名：使用英文（符合 Python 命名规范）
- 代码注释：使用中文
- 文档（Markdown）：全部使用中文
- 错误信息和日志：使用英文（便于国际化和调试）

---

## 项目定位

**MyReactAgent** 是一个从零开始、纯手工实现的 ReAct Agent 框架，目标是对标 LangChain / LangGraph / OpenAI Agents SDK 等主流框架。

**核心约束**：
- 只允许使用 `openai` SDK、`litellm` 等基础模型调用库
- **禁止**使用任何 Agent 框架库（LangChain、LangGraph、agents-python、Google ADK、AutoGen、CrewAI 等）
- Phase 1：通过 `base_url` 支持 OpenAI 协议兼容提供商
- Phase 2 起：通过 `litellm` 支持 Anthropic Claude、Google Gemini、Cohere、AWS Bedrock 等非 OpenAI 原生协议提供商

**双重目标**：
1. **学习**：通过手动实现理解 Agent 框架底层机制，代码可读性优先
2. **生产**：最终产出可投入实际项目使用的框架，Phase 4 对标主流框架能力

---

## 技术栈

| 类别 | 选型 |
|------|------|
| 编程语言 | Python 3.11+ |
| LLM 调用（核心） | `openai` SDK（OpenAI 及兼容协议提供商） |
| LLM 调用（扩展） | `litellm`（可选，Phase 2 前置；支持 100+ provider） |
| 数据验证 | `pydantic` v2 |
| 长期记忆存储 | `BaseMemoryService` 可插拔抽象；默认 `InMemoryMemoryService`；`ChromaMemoryService` 为可选内置适配器 |
| 异步框架 | `asyncio`（Phase 2 起引入） |
| Web 服务 | `FastAPI`（Phase 4 引入） |
| 测试框架 | `pytest` + `pytest-mock` |

---

## 分阶段实现计划

### Phase 1 — MVP：单 Agent + 工具调用（同步）

**目标**：跑通核心 ReAct 循环，代码清晰可读

**完成标志**：`examples/01_basic_tool_use.py` 端到端运行成功

### Phase 1.5（前置任务）— 多 Provider 模型支持（litellm 接入）

**目标**：LLMClient 升级为后端无关接口，接入 litellm 支持 Anthropic、Gemini 等非 OpenAI 原生 provider

**完成标志**：`ReactAgent(model="anthropic/claude-opus-4-7")` 可正常运行，现有 OpenAI 测试全部兼容

**性质**：独立于 Phase 2 的前置任务，仅改动 `LLMClient`，不影响 Agent 架构

### Phase 2 — 流式响应 + 多 Agent（引入 async）

**目标**：支持实时流式输出，实现层级式多 Agent 编排

**完成标志**：`examples/03_streaming_agent.py` + `examples/04_multi_agent.py` 通过

### Phase 3 — 长短期记忆

**目标**：支持对话历史管理和跨会话语义检索

**完成标志**：`examples/02_memory_agent.py` 展示跨会话记忆召回

### Phase 4 — 生产级（对标 LangChain / OpenAI Agents）

**目标**：完整生产能力，前后端分离，支持 MCP 和 Skill 生态

新增能力：
- **可观测性**：`BaseCallbackHandler` 系统 + `OpenTelemetryCallbackHandler`
- **Human-in-the-Loop**：`is_destructive` 工具标记 + 暂停/恢复状态持久化
- **重试与降级**：指数退避重试 + fallback 模型链 + 熔断器
- **上下文压缩**：基于 LLM 的历史摘要策略
- **MCP 支持**：`MCPToolLoader` 接入任意 MCP Server
- **Skill 系统**：标准化 Skill 打包格式，支持社区共享
- **Web 服务层**：FastAPI + SSE 流式接口 + REST 接口
- **多模态输入**：图像、音频等非文本内容的工具调用与消息传递支持

---

## 项目宪法

完整的 18 条宪法原则见 `.specify/memory/constitution.md`。

**宪法摘要（开发时须遵守）**：
1. 可读性优先，分阶段质量标准
2. 最小化依赖，每个依赖需有充分理由（litellm 已列为官方背书目标）
3. 显式优于隐式，禁止魔法行为
4. 层次边界不可越界（utils → tools → llm/memory → agent → server）
5. 接口从第一阶段预留，实现逐阶段递进
6. Callback Hook 可观测性，核心代码不含 trace 逻辑
7. 统一事件格式，SSE 优先对接前端
8. Phase 1 同步，Phase 2 起引入 async
9. 自动重试 + 降级，生产环境不允许程序崩溃
10. 每个核心模块必须有对应测试
11. Human-in-the-Loop：不可逆操作需人工确认
12. 会话状态完全隔离，零全局可变状态
13. 框架内置上下文窗口管理，不甩给用户
14. 工具参数和 Agent 输出统一走 Pydantic 验证
15. 安全边界：Prompt Injection 防护 + 工具权限分级
16. 生态兼容：MCP 协议 + Skill 打包 + 多模态输入（Phase 1 预留 Union schema，Phase 4 实现）
17. ReAct 循环终止规范：主终止信号 / 安全兜底 / NextStep 枚举模式
18. 模型后端可插拔：LLMClient 后端无关，litellm optional dep，`provider/model` 命名规范

---

## 开发规范

### 运行测试

```bash
# 单元测试（无需真实 API）
pytest tests/ -v

# 集成测试（需要真实 API Key）
RUN_INTEGRATION_TESTS=1 pytest tests/ -v -m integration
```

### 运行示例

```bash
# Phase 1
python examples/01_basic_tool_use.py

# Phase 2
python examples/03_streaming_agent.py
python examples/04_multi_agent.py

# Phase 3
python examples/02_memory_agent.py
```

### 环境变量

```bash
# ── OpenAI / OpenAI 兼容提供商（Phase 1）────────────────────────
OPENAI_API_KEY=...          # OpenAI API Key
OPENAI_BASE_URL=...         # 可选：覆盖为其他 OpenAI 兼容提供商（如 DeepSeek、Qwen）
OPENAI_MODEL=gpt-4o-mini    # 默认模型（不含 / 的名称走 openai SDK）

# ── 非 OpenAI 原生 Provider（Phase 1.5+，需安装 litellm）────────
ANTHROPIC_API_KEY=...       # Anthropic Claude（model="anthropic/claude-opus-4-7"）
GEMINI_API_KEY=...          # Google Gemini（model="gemini/gemini-2.5-flash"）
COHERE_API_KEY=...          # Cohere（model="cohere/command-r-plus"）
# 其他 provider 参见：https://docs.litellm.ai/docs/providers

# ── 测试与调试 ──────────────────────────────────────────────────
RUN_INTEGRATION_TESTS=1     # 启用集成测试（需真实 API Key）
LITELLM_LOG=DEBUG           # 可选：litellm 详细日志
```

### 模型命名规范

| 格式 | 示例 | 后端 | 安装要求 |
|------|------|------|---------|
| `model-name`（无斜杠） | `gpt-4o-mini`、`o3` | openai SDK | 仅需核心包 |
| `provider/model` | `anthropic/claude-opus-4-7` | litellm | `pip install myreactagent[litellm]` |
| `provider/model` | `gemini/gemini-2.5-flash` | litellm | 同上 |
| `provider/model` | `cohere/command-r-plus` | litellm | 同上 |

传入 `provider/model` 格式但未安装 litellm 时，框架抛出带安装指引的异常。

---

## 虚拟环境铁律

**所有 `pip install`、`python` 执行、`pytest` 运行，必须在项目虚拟环境中进行。**

```bash
# 首次创建（项目根目录）
python -m venv .venv

# 每次进入（macOS/Linux）
source .venv/bin/activate

# 验证（应显示 .venv 路径，而非 /opt/miniconda3 或系统 Python）
which python
```

**禁止**向全局 conda 环境或系统 Python 安装依赖。如果 `which python` 显示的不是项目 `.venv` 路径，必须先激活虚拟环境再执行任何命令。

---

## 阶段启动规范

开始新阶段前，MUST 先阅读 `specs/deferred-items.md`。

---

## Codex 开发流程

1. 开始实现前，先确认当前分支和工作区状态，避免混入无关改动。
2. 规格驱动任务优先读取当前功能目录下的 `spec.md`、`plan.md`、`tasks.md`、`research.md`、`data-model.md` 和 `contracts/`。
3. Phase 3 实现必须从 `specs/004-memory-system/tasks.md` 的 T001 开始，按依赖顺序推进。
4. 每个核心模块变更必须同步补充或更新测试。
5. 所有 `python`、`pip install`、`pytest` 命令必须使用项目 `.venv`。
6. 不删除 `.specify/`、`specs/`、Phase 3 调研文档或历史 Claude 配置，除非用户明确要求。
7. 提交时优先保持小而清晰的提交边界：规格基线、Codex 适配、功能实现、测试修复分别提交。

---

<!-- SPECKIT START -->
## 已完成阶段

| 阶段 | 功能 | 分支 | 完成日期 |
|------|------|------|---------|
| Phase 1 | MVP 单 Agent + 工具调用（同步） | `001-phase1-mvp-prototype` | 2026-05-09 |
| Phase 1.5 | 多 Provider 模型支持（litellm 接入） | `002-litellm-multi-provider` | 2026-05-10 |
| Phase 2 | 流式响应 + 多 Agent 编排（async） | `003-async-multi-agent` | 2026-05-11 |

## 当前功能计划

**功能**: 长短期记忆（Phase 3）  
**规划文档**: `specs/004-memory-system/plan.md`  
**下一步**: 运行 `/speckit-tasks` 生成任务拆分，然后 `/speckit-implement` 开始实现  
**参考文档**: `specs/deferred-items.md`（DI-001、DI-002 为 Phase 3 主要延迟项）
<!-- SPECKIT END -->
