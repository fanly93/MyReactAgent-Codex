# Tasks: LiteLLM 多 Provider 模型后端接入

**Input**: `specs/002-litellm-multi-provider/`  
**Branch**: `002-litellm-multi-provider` | **Date**: 2026-05-11  
**Prerequisites**: plan.md ✅ spec.md ✅ research.md ✅ data-model.md ✅ contracts/ ✅

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: 可与同阶段其他 [P] 任务并行（不同文件，无依赖）
- **[Story]**: 对应 spec.md 中的用户故事（US1/US2/US3）
- 每个 task 粒度 = 一次可独立 commit

---

## Phase 1: Setup（共享基础设施）

**目的**: 声明新的可选依赖，为后续任务提供安装入口

- [x] T001 在 `pyproject.toml` 中新增 `[project.optional-dependencies].litellm = ["litellm>=1.0"]`

---

## Phase 2: Foundational（阻塞性前置条件）

**目的**: 所有 User Story 实现前必须完成的核心基础设施

**⚠️ CRITICAL**: Phase 3~5 的所有任务依赖此阶段全部完成

- [x] T002 [P] 新建 `myreactagent/exceptions.py`，实现 `LiteLLMNotInstalledError(ImportError)` 异常类，消息格式：`"litellm is required for '{model}'. Install it with: pip install myreactagent[litellm]"`
- [x] T003 完整重构 `myreactagent/llm/client.py` — 双后端路由（依赖 T002）：
  - 新增 `_use_litellm: bool`（`"/" in model`）、`self._api_key` 保存
  - `__init__()` litellm fail-fast 检测：litellm 未装时构造即抛 `LiteLLMNotInstalledError`；litellm 已装时 `self._client = None`
  - 提取 `_chat_via_openai()` / `_stream_via_openai()` 私有方法
  - 实现 `_chat_via_litellm()` — `litellm.completion(model, messages, num_retries=3, api_key=self._api_key if set, tools=tools if set)`
  - 实现 `_stream_via_litellm()` — 同上加 `stream=True`；**过滤空 choices chunk**（`if not chunk.choices: continue`），防止 spec Edge Case 4 的 IndexError
  - `chat()` / `chat_stream()` 基于 `_use_litellm` 完整分发
  - 新增 `async def achat()` / `async def achat_stream()` Phase 2 RESERVED 存根（`raise NotImplementedError("async interface reserved for Phase 2")`），满足宪法 V 接口预留 + XVIII §5 豁免条件
  - 返回类型注解更新为 `Any`（duck typing，向上兼容）
  - 全部 91 个现有单元测试通过

**Checkpoint**: 基础架构就绪（无中间破损状态），现有测试全部通过，User Story 实现可以开始

---

## Phase 3: User Story 1 — 非 OpenAI 原生模型支持（Priority: P1）🎯 MVP

**Goal**: 开发者通过 `provider/model` 格式 model 名称，透明调用 Anthropic、Gemini 等非 OpenAI 原生 provider，Agent 代码零修改

**Independent Test**: `ReactAgent(model="anthropic/claude-opus-4-7")` 完成含工具调用的完整 ReAct 循环并返回正确答案（集成测试，`RUN_INTEGRATION_TESTS=1`）

### US1 单元测试

- [x] T004 [US1] `tests/unit/test_llm_client.py` — 新增 litellm 路径单元测试（mock `litellm.completion`）：
  - `test_litellm_chat_success` — 验证返回值透传
  - `test_litellm_chat_with_tools` — 验证 tools 参数传入 litellm
  - `test_litellm_stream_success` — mock 流式响应，验证 chunk 迭代
  - `test_litellm_stream_empty_choices` — mock 含空 choices 的 chunk，验证框架跳过不抛 IndexError（覆盖 spec Edge Case 4）

**Checkpoint**: US1 功能完整，litellm 路径非流式和流式均可用，空 choices 防护验证通过

---

## Phase 4: User Story 2 — 现有 OpenAI 用户零感知升级（Priority: P1）

**Goal**: 使用 OpenAI 模型的现有开发者，框架升级后无需任何代码修改，所有测试继续通过

**Independent Test**: 未安装 litellm 的干净环境中，`pytest tests/unit/ -v` 全部测试通过

### US2 单元测试

- [x] T005 [US2] `tests/unit/test_llm_client.py` — 新增向后兼容单元测试：
  - `test_litellm_model_detection` — model 含 `/` 时 `_use_litellm=True`
  - `test_openai_model_detection` — model 不含 `/` 时 `_use_litellm=False`，仍使用 openai SDK
  - `test_multiple_slash_model` — `azure/openai/gpt-4o` 等多斜杠 model 走 litellm 路径

**Checkpoint**: US1 + US2 均可独立验证，向后兼容确认

---

## Phase 5: User Story 3 — 依赖缺失时获得明确安装指引（Priority: P2）

**Goal**: litellm 未安装时，开发者在构造 `LLMClient` 的瞬间即获得包含 pip 安装命令的明确错误，而非难以理解的 `ImportError`

**Independent Test**: 未安装 litellm 的环境中，创建 `LLMClient(model="anthropic/claude-opus-4-7")` 立即抛出 `LiteLLMNotInstalledError`，消息含 `pip install myreactagent[litellm]`

### US3 单元测试

- [x] T006 [US3] `tests/unit/test_llm_client.py` — 新增错误路径 + api_key 单元测试：
  - `test_litellm_not_installed_at_init` — mock `builtins.__import__` 使 litellm 不可用，验证构造时即抛 `LiteLLMNotInstalledError`，消息含 pip 命令
  - `test_litellm_api_key_forwarded` — 验证 `api_key` 构造参数透传给 `litellm.completion(api_key=...)`

**Checkpoint**: 全部 3 个 User Story 可独立验证

---

## Phase N: Polish & 收尾

**目的**: 公开 API 导出、smoke 验证、集成测试

- [x] T007 [P] `myreactagent/__init__.py` — 新增 `from myreactagent.exceptions import LiteLLMNotInstalledError`，在 `__all__` 中追加 `"LiteLLMNotInstalledError"`；在 `tests/unit/test_llm_client.py` 补充 smoke import 测试：`from myreactagent import LiteLLMNotInstalledError`（验证公开 API 路径可用，覆盖 contracts §3）
- [x] T008 新建 `tests/integration/test_multi_provider.py` — `RUN_INTEGRATION_TESTS=1` 门控集成测试：
  - SC-001：Anthropic Claude 含工具调用完整 ReAct 循环返回正确答案
  - SC-004：Anthropic Claude 非流式与流式输出内容一致性
  - SC-005：`examples/01_basic_tool_use.py` 冒烟运行（现有 OpenAI 示例继续通过，含 litellm 已安装环境下的回归验证）

---

## 依赖与执行顺序

### 阶段依赖

- **Phase 1 Setup**: 无依赖，立即开始
- **Phase 2 Foundational**: T001 完成后开始（T002 可与 T001 并行；T003 依赖 T002）
- **Phase 3 US1**: 依赖 T003 完成（T004 独立文件，T003 完成即可开始）
- **Phase 4 US2**: 依赖 T003 完成，T005 追加到同一测试文件（在 T004 后）
- **Phase 5 US3**: 依赖 T003 完成，T006 追加到同一测试文件（在 T005 后）
- **Phase N Polish**: T007 依赖 T002（exceptions.py 需存在）；T008 依赖 T003 + T004

### 任务内顺序

- T001 → T002（T002 可在 T001 提交后立即开始）
- T002 → T003（T003 导入 LiteLLMNotInstalledError，必须等 T002）
- T003 → T004 → T005 → T006（同一测试文件，顺序追加）
- T007 可与 T005/T006 并行（不同文件）
- T008 在 T003 + T004 完成后开始

---

## 并行执行示例

### Phase 2 启动

```bash
# T001 提交后，T002 立即开始（不同文件）
Task: "更新 pyproject.toml 添加 litellm optional dep"                        # T001
Task: "新建 myreactagent/exceptions.py 添加 LiteLLMNotInstalledError"         # T002（T001 后）
Task: "完整重构 myreactagent/llm/client.py 双后端路由"                         # T003（T002 后）
```

### Phase N 并行收尾

```bash
# T007 可与 T006 并行（不同文件）
Task: "更新 __init__.py 导出 + smoke import 测试"                              # T007
Task: "追加 US3 单元测试到 test_llm_client.py"                                 # T006
# 完成后：T008 开始
```

---

## 实现策略

### MVP 优先（US1 + US2）

1. Phase 1 + Phase 2（T001~T003）
2. Phase 3 US1（T004）
3. Phase 4 US2（T005）
4. **停下来验证**：`pytest tests/unit/ -v` 全部通过
5. **MVP 交付**：litellm 路径可用，openai 路径向后兼容，无中间破损状态

### 完整交付顺序

T001 → T002 → T003 → T004 → T005 → T006 → T007 → T008

### 每次提交验证

每个 task 完成后运行：
```bash
pytest tests/unit/ -v   # 全部单元测试必须通过
```

---

## 任务统计

| 阶段 | 任务数 | 覆盖 |
|------|--------|------|
| Phase 1 Setup | 1 | T001 |
| Phase 2 Foundational | 2 | T002~T003 |
| Phase 3 US1 (P1) | 1 | T004 |
| Phase 4 US2 (P1) | 1 | T005 |
| Phase 5 US3 (P2) | 1 | T006 |
| Phase N Polish | 2 | T007~T008 |
| **合计** | **8** | |

**单元测试覆盖**：9 个新测试（FR-008 要求 + Edge Case 4 + smoke import）+ 91 个现有测试全部保留  
**集成测试**：3 个场景（SC-001、SC-004、SC-005），`RUN_INTEGRATION_TESTS=1` 门控
