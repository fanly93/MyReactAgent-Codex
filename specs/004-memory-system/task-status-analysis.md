# Phase 3 任务断点分析：长短期记忆系统

**生成日期**：2026-05-21  
**当前仓库**：`/Users/tanglin/VibeCoding/MyReactAgent-Codex`  
**当前分支**：`codex-004-memory-system-migration`  
**当前远端**：`https://github.com/fanly93/MyReactAgent-Codex.git`  
**当前 HEAD**：`1807bf3 docs: add Codex project guidance`

---

## 1. 总结结论

之前任务停在 **Phase 3 规格驱动开发的“实现前准备完成”阶段**。

具体来说，Claude Code 阶段已经完成：

1. Phase 3 记忆系统的规格文档、计划文档、调研文档、数据模型、契约草案、快速开始文档。
2. Phase 3 的任务拆分 `tasks.md`。
3. 实现前门控清单 `impl-gate.md`，状态为 31/31 通过。
4. 迁移到 Codex 后的基线提交和 Codex 项目规则提交。
5. 新 GitHub 仓库推送，当前迁移分支和历史阶段分支均已上传。

但 Phase 3 的实际代码实现尚未开始：

- `specs/004-memory-system/tasks.md` 中 T001 到 T026（含补充任务 T004b、T023b）全部仍为 `[ ]`。
- `pyproject.toml` 尚未新增 `[memory]` optional extra。
- `TokenCounter`、`MemoryEntry`、`BaseMemoryService`、`InMemoryMemoryService`、`ContextSummarizer`、`RecallMemoryTool` 等 Phase 3 核心模块均不存在。
- `ConversationMemory` 和 `ToolRegistry` 仍保留 Phase 1/2 的字符级或消息数级逻辑，并带有 Phase 3 TODO。
- Phase 3 示例 `examples/02_memory_agent.py` 尚不存在。

因此，下一次接续开发的真实起点是：

> 从 `specs/004-memory-system/tasks.md` 的 **T001** 开始实现。  
> 不需要重新跑 `/speckit-specify`、`/speckit-plan`、`/speckit-tasks`，除非要修改需求范围。

---

## 2. Git 与迁移状态

### 2.1 当前提交链

当前最新提交：

```text
1807bf3 docs: add Codex project guidance
b0cbad7 docs: capture phase 3 planning baseline
29833d1 feat(phase2): 流式响应 + 多 Agent 编排完整实现并归档
8b75bae feat: Phase 1.5 — LiteLLM 多 Provider 模型后端接入
8c22eff chore: deny 列表只保留 rm -rf，.env 读取改为按需用户确认
```

关键断点提交：

| 提交 | 含义 | 判断 |
|------|------|------|
| `29833d1` | Phase 2 完成提交 | 代码实现停在 Phase 2 完整状态 |
| `b0cbad7` | Phase 3 规划基线提交 | 只新增规格、调研、任务和清单，不含实现代码 |
| `1807bf3` | Codex 迁移适配提交 | 只新增 `AGENTS.md`、`.agents/skills`、`.codex/config.toml` |

### 2.2 远端推送状态

这些分支已推送到新仓库：

```text
main
001-phase1-mvp-prototype
002-litellm-multi-provider
003-async-multi-agent
004-memory-system
codex-004-memory-system-migration
```

当前工作分支 `codex-004-memory-system-migration` 已跟踪：

```text
origin/codex-004-memory-system-migration
```

### 2.3 Speckit 分支命名问题

执行 Speckit 前置检查时，当前分支会失败：

```text
ERROR: Not on a feature branch. Current branch: codex-004-memory-system-migration
Feature branches should be named like: 001-feature-name, 1234-feature-name, or 20260319-143022-feature-name
```

原因：当前分支以 `codex-` 开头，不符合 Speckit 的 feature branch 命名规则。

但 `.specify/feature.json` 已正确指向：

```json
{
  "feature_directory": "specs/004-memory-system"
}
```

接下来如果要使用 `.agents/skills/speckit-implement` 或 `.specify/scripts/bash/check-prerequisites.sh`，建议先处理分支命名：

1. 推荐新建有效分支：`004-memory-system-codex`，从当前 HEAD 开始。
2. 或将当前迁移分支重命名为符合规则的分支。
3. 不建议直接在旧的 `004-memory-system` 分支上继续，因为它当前指向 `29833d1`，不包含迁移基线和 Codex 适配提交。

---

## 3. 规格资产完成情况

### 3.1 Phase 3 文档资产

`specs/004-memory-system/` 中已存在：

```text
spec.md
plan.md
research.md
data-model.md
quickstart.md
tasks.md
contracts/memory_service.py
contracts/token_counter.py
checklists/requirements.md
checklists/impl-gate.md
```

判断：Phase 3 的规格驱动文档资产已经完整生成。

### 3.2 调研资产

`explore_docs/02_memory_analysis/` 中已存在 10 份调研文档：

```text
00_lead_summary.md
01_competitive_analysis_memory.md
02_langchain_memory.md
03_langgraph_memory.md
04_deepagents_memory.md
05_adk_memory.md
06_agentscope_memory.md
07_hermes_memory.md
08_openai_agents_memory.md
09_langchain_family_comparison.md
```

判断：Claude 阶段已经完成了记忆系统竞品和参考实现分析。后续实现时应作为参考，但不能直接复制 Agent 框架实现。

### 3.3 清单状态

`requirements.md`：全部 `[X]`。  
`impl-gate.md`：全部 `[X]`，结论为：

```text
状态: ✅ 全部通过（31/31）
下一步: 执行 /speckit-implement 开始 Phase 3 代码实现
```

判断：从规格流程看，已到“可以开始实现”的位置。

---

## 4. 代码实现完成情况

### 4.1 当前代码仍是 Phase 2 状态

当前源码目录中与 Phase 3 相关的实际文件只有：

```text
myreactagent/memory/__init__.py
myreactagent/memory/conversation.py
```

尚不存在：

```text
myreactagent/memory/token_counter.py
myreactagent/memory/compression/
myreactagent/memory/service/
myreactagent/schemas/memory.py
myreactagent/tools/memory.py
tests/unit/test_token_counter.py
tests/unit/test_memory_service.py
tests/unit/test_react_agent_memory.py
tests/integration/test_chroma_service.py
tests/unit/test_tools_memory.py
examples/02_memory_agent.py
```

### 4.2 已存在的 Phase 3 路标 TODO

`myreactagent/memory/conversation.py` 中仍有：

```python
# TODO Phase 3: 升级为 token-aware 截断（tiktoken），新增 summarize 策略。
```

当前 `ConversationMemory` 仍然只支持：

- `max_messages`
- `keep_last_n`
- 消息数滑动窗口截断
- system 消息保护
- tool_call/tool_result 原子对保护

尚未支持：

- `max_tokens`
- `token_counter`
- `strategy`
- `summarizer`
- token-aware 截断
- summarize 策略
- `ConfigurationError` 校验

`myreactagent/tools/registry.py` 中仍有：

```python
# TODO Phase 3: 升级为 token-aware 截断（tiktoken），支持全局默认和工具级覆盖。
MAX_TOOL_OUTPUT_CHARS = 8000
```

当前工具输出截断仍是字符级：

- 固定 `MAX_TOOL_OUTPUT_CHARS=8000`
- 不支持 token 计数
- 不支持 `BaseTool.max_output_tokens`

### 4.3 Agent 集成尚未开始

`myreactagent/agent/react.py` 当前构造参数没有：

- `memory_service`
- `auto_archive`
- `user_id`

`run()` / `arun()` 没有：

- `run_session_id`
- pre-loop 记忆注入
- post-loop 自动归档
- memory callback 事件

`LLMClient` 没有：

- `async embed(text: str) -> list[float]`

`BaseCallbackHandler` 没有：

- `on_memory_search_start`
- `on_memory_search_end`
- `on_memory_add`

---

## 5. 测试基线

### 5.1 本次核验命令

使用项目虚拟环境执行：

```bash
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m pytest tests -q -m 'not integration'
```

### 5.2 结果

```text
126 passed in 1.56s
126 passed, 1 skipped, 8 deselected in 0.46s
```

判断：

1. 当前 Phase 2 代码基线健康。
2. 无需 API Key 的测试可通过。
3. Phase 3 相关测试尚未创建，因此测试通过不能说明 Phase 3 已实现。

### 5.3 环境注意

当前 `.venv/bin/python --version` 输出：

```text
Python 3.13.12
```

项目声明为 Python 3.11+，因此 3.13 可运行现有测试。但如果后续新增依赖（特别是 `chromadb`）在 3.13 上出现兼容问题，需要考虑使用 Python 3.11/3.12 重新创建 `.venv`。

---

## 6. tasks.md 逐项状态矩阵

状态说明：

- `未开始`：代码中未发现对应实现文件、参数、测试或导出。
- `已有基础`：Phase 1/2 已有相关旧逻辑，但不满足 Phase 3 任务要求。
- `文档完成`：规格或契约已写好，但源码未实现。

| 任务 | 目标 | 当前状态 | 证据 | 接续建议 |
|------|------|----------|------|----------|
| T001 | 新增 `[memory]` optional extra | 未开始 | `pyproject.toml` 只有 `dev`、`litellm` extras | 下一步第一个实现 |
| T002 | 创建 `memory/compression/`、`memory/service/`、`schemas/` | 部分已有基础 | `myreactagent/schemas/` 已存在；`compression/`、`service/` 不存在 | 与 T001 同批完成 |
| T003 | 实现 `TokenCounter` | 未开始 | `myreactagent/memory/token_counter.py` 不存在 | T001/T002 后立即做 |
| T004 | TokenCounter 测试 | 未开始 | `tests/unit/test_token_counter.py` 不存在 | 跟 T003 同批 |
| T004b | TokenCounter 集成精度测试 | 未开始 | `tests/integration/test_token_counter_accuracy.py` 不存在 | T003 后补充，需 `RUN_INTEGRATION_TESTS=1` |
| T005 | 创建 `MemoryEntry` | 未开始 | `myreactagent/schemas/memory.py` 不存在 | 可与 T003 并行 |
| T006 | 新增 memory callback hooks | 未开始 | `BaseCallbackHandler` 只有 agent/llm/tool/error 事件 | 可与 T003/T005 并行 |
| T007 | `BaseTool.max_output_tokens` | 未开始 | `BaseTool` 无该字段 | 依赖 T003 前可先加字段 |
| T008 | 工具输出 token-aware 截断 | 已有基础但 Phase 3 未开始 | `ToolRegistry` 只有字符级 `MAX_TOOL_OUTPUT_CHARS` | 依赖 T003/T007 |
| T009 | `ConversationMemory` token-aware sliding_window | 已有基础但 Phase 3 未开始 | 当前仅消息数截断 | 依赖 T003 |
| T010 | `ContextSummarizer` | 未开始 | `memory/compression/summarizer.py` 不存在 | 可与 T009 并行 |
| T011 | `strategy="summarize"` 集成 | 未开始 | `ConversationMemory` 无 strategy 参数 | 依赖 T009/T010 |
| T012 | ConversationMemory token-aware 测试 | 未开始 | 只有旧 `tests/unit/test_memory.py` | 依赖 T008/T011 |
| T013 | `BaseMemoryService` | 未开始 | `memory/service/base.py` 不存在 | 依赖 T005 |
| T014 | `InMemoryMemoryService` | 未开始 | `memory/service/in_memory.py` 不存在 | 依赖 T013 |
| T015 | InMemoryMemoryService 测试 | 未开始 | `tests/unit/test_memory_service.py` 不存在 | 依赖 T014 |
| T016 | ReactAgent 新增 memory 参数与 `run_session_id` | 未开始 | `ReactAgent.__init__`、`run()`、`arun()`、`run_stream()`、`arun_stream()` 无相关参数 | 依赖 T006/T013 |
| T017 | pre-loop 长期记忆注入 | 未开始 | 无 `_inject_long_term_memories()` | 依赖 T016 |
| T018 | post-loop 自动归档 | 未开始 | 无 `_archive_session()` | 依赖 T016；需只归档本次 run 新增消息 |
| T019 | ReactAgent + MemoryService 集成测试 | 未开始 | `tests/unit/test_react_agent_memory.py` 不存在 | 依赖 T016-T018 |
| T020 | `LLMClient.embed()` | 未开始 | `LLMClient` 只有 chat/stream/achat/astream | 可与 US2 部分并行 |
| T021 | `ChromaMemoryService` | 未开始 | `memory/service/chroma.py` 不存在 | 依赖 T013/T020，可选内置适配器，不绑定框架核心 |
| T022 | Chroma 集成测试 | 未开始 | `tests/integration/test_chroma_service.py` 不存在 | 依赖 T021，可选增强 |
| T023 | `RecallMemoryTool` | 未开始 | `myreactagent/tools/memory.py` 不存在 | 依赖 T013 |
| T023b | RecallMemoryTool 测试 | 未开始 | `tests/unit/test_tools_memory.py` 不存在 | 依赖 T023 |
| T024 | 更新 `memory/__init__.py` 导出 | 未开始 | 文件为空 | 最终阶段 |
| T025 | 更新 `memory/service/__init__.py` 导出 | 未开始 | 目录不存在 | 最终阶段 |
| T026 | 创建 `examples/02_memory_agent.py` | 未开始 | 示例目录只有 01、03、04 | 最终门控 |

结论：没有任何 Phase 3 task 达到可勾选 `[X]` 的实现状态。本断点文档已按后续一致性修订同步测试路径与补充任务，但状态判断仍然成立。

---

## 7. 需求覆盖与断点判断

### 7.1 已完成到哪里

从 Speckit 流程看：

```text
/speckit-specify ✅
/speckit-plan ✅
/speckit-tasks ✅
实现前 checklist ✅
/speckit-implement ❌ 未开始
```

从代码实现看：

```text
Phase 1 ✅
Phase 1.5 ✅
Phase 2 ✅
Phase 3 规划 ✅
Phase 3 实现 ❌ 未开始
```

### 7.2 真正断点

真正断点是：

> `specs/004-memory-system/tasks.md` 已生成，但还没有执行 T001。

这意味着下一次任务不应该重新设计记忆系统，而应该严格接上任务清单：

1. 先处理分支命名，让 Speckit 工具能正常识别当前 feature。
2. 从 T001/T002 建立依赖和目录结构。
3. 完成 T003/T004，先把 `TokenCounter` 和测试立住。
4. 并行推进 T005/T006，为长期记忆和 callback 打基础。
5. 进入 US1 的 token-aware 截断。

---

## 8. 下一步推荐执行顺序

### 8.1 实现前准备

建议先创建符合 Speckit 规则的新工作分支：

```bash
git switch -c 004-memory-system-codex
```

原因：

- 当前分支 `codex-004-memory-system-migration` 会让 Speckit 前置检查失败。
- `004-memory-system-codex` 保留数字前缀，符合 Speckit feature branch 规则。
- 新分支从当前 HEAD 创建，可保留迁移基线和 Codex 规则。

### 8.2 第一批实现任务

建议第一批只做 Setup + Foundation，不直接碰 Agent 集成：

```text
T001 新增 [memory] / [chroma] optional extra
T002 创建目录和 __init__.py
T003 实现 TokenCounter
T004 编写 TokenCounter 测试
T004b 编写 TokenCounter 集成精度测试
T005 创建 MemoryEntry
T006 新增 memory callback hooks
```

第一批验收命令：

```bash
.venv/bin/python -m pytest tests/unit/test_token_counter.py tests/unit/test_callbacks.py -q
.venv/bin/python -m pytest tests -q -m 'not integration'
```

### 8.3 第二批实现任务

第二批做 US1 的最小可交付：

```text
T007 BaseTool.max_output_tokens
T008 ToolRegistry token-aware 输出截断
T009 ConversationMemory token-aware sliding_window
T010 ContextSummarizer
T011 summarize 策略集成
T012 ConversationMemory token-aware 测试
```

第二批验收命令：

```bash
.venv/bin/python -m pytest tests/unit/test_token_counter.py tests/unit/test_memory.py -q
.venv/bin/python -m pytest tests -q -m 'not integration'
```

### 8.4 第三批实现任务

第三批做 US2 核心，不先做 Chroma：

```text
T013 BaseMemoryService
T014 InMemoryMemoryService
T015 InMemoryMemoryService 测试
T016 ReactAgent memory 参数
T017 pre-loop 记忆注入
T018 post-loop 自动归档
T019 ReactAgent + MemoryService 测试
```

注意：T021/T022 的 ChromaDB 是可选内置适配器，不阻塞 US2 核心验收；长期记忆核心只依赖 `BaseMemoryService`，开发者可自行接入其他向量数据库或非向量存储。

### 8.5 第四批实现任务

最后做主动召回和完成门控：

```text
T020 LLMClient.embed()
T021 ChromaMemoryService
T022 Chroma 集成测试
T023 RecallMemoryTool
T023b RecallMemoryTool 测试
T024/T025 导出符号
T026 examples/02_memory_agent.py
```

---

## 9. 风险与注意事项

### 9.1 不要重复生成任务

当前 `tasks.md` 已经完整且门控通过。除非要改需求，否则不要重新运行 `/speckit-tasks`，避免覆盖已经审过的任务拆分。

### 9.2 当前测试目录命名与 tasks.md 不完全一致

现有测试在 `tests/unit/` 和 `tests/integration/` 下；任务清单已建议使用该结构，避免新增根级测试文件。

后续实现时有两种选择：

1. 按 tasks.md 新建根级测试文件。
2. 遵循现有项目结构，放入 `tests/unit/`，并在提交说明中保持任务 ID 对应关系。

建议优先遵循现有项目结构：

```text
tests/unit/test_token_counter.py
tests/unit/test_memory_service.py
tests/unit/test_react_agent_memory.py
tests/unit/test_tools_memory.py
tests/integration/test_chroma_service.py
```

### 9.3 `.venv` Python 版本

当前 `.venv` 是 Python 3.13.12。基础测试通过，但 ChromaDB 等依赖后续可能对 Python 3.13 支持不稳定。

如果 T001 安装 `[memory]` extra 时遇到依赖兼容问题，建议用 Python 3.11 或 3.12 重建 `.venv`。

### 9.4 现有 `ConversationMemory` 不是 per-run

规格中对每次 `run()` 与长期记忆归档的关系做了定义，但当前 `ReactAgent` 的 `_memory` 是实例级对象，会跨多次 `run()` 保留短期历史。

后续 T016-T018 实现时要非常小心：

- 长期记忆的 `session_id` 应使用单次 `run_id` 或传入的 `run_session_id`。
- 自动归档应只归档本次 run 的新增消息，而不是把 Agent 实例历史全部重复归档。
- 若继续沿用实例级 `ConversationMemory`，需要明确切片本次 run 的消息范围。

这是后续实现中最容易引入隐性 bug 的位置。

### 9.5 memory callback 与 warning 语义要统一

规格要求记忆失败时发出 warning 级别事件，但现有 callback 系统没有独立 warning 事件，只有 `on_error` 携带 `warning=True` 的先例。

建议 T006/T016-T019 中统一策略：

- 成功路径：`on_memory_search_start`、`on_memory_search_end`、`on_memory_add`
- 失败但非致命：继续使用 `on_error`，`data.warning=True`
- 不让 callback 影响控制流

---

## 10. 可直接交给下一轮实现的起点

下一轮推荐提示词：

```text
请从 specs/004-memory-system/tasks.md 的 T001 开始实现 Phase 3。
先创建符合 Speckit 规则的工作分支 004-memory-system-codex。
本轮只实现 T001-T006，并按现有 tests/unit 结构补测试。
不要实现 US1/US2/US3 的后续任务。
所有 Python/pytest 命令必须使用 .venv。
```

如果希望一次性推进 US1，可以改为：

```text
请从 specs/004-memory-system/tasks.md 的 T001 开始实现 Phase 3。
完成 T001-T012，也就是 Setup、Foundation 和 US1 token-aware 截断。
先跑 tests/unit 相关测试，再跑 .venv/bin/python -m pytest tests -q -m 'not integration'。
```

---

## 11. 最终断点声明

**之前任务停止点**：

> Phase 3 记忆系统已经完成“规格 + 计划 + 调研 + 任务拆分 + 实现前门控”，但未进入任何代码实现任务。

**接续起点**：

> `specs/004-memory-system/tasks.md` → T001。

**当前可依赖基线**：

> Phase 2 代码测试通过：`126 passed, 1 skipped, 8 deselected`。

**当前最大阻塞项**：

> 当前分支名不符合 Speckit feature branch 规则。开始 `/speckit-implement` 前应创建或切换到有效分支，例如 `004-memory-system-codex`。
