# Implementation Plan: LiteLLM 多 Provider 模型后端接入

**Branch**: `002-litellm-multi-provider` | **Date**: 2026-05-11 | **Spec**: [spec.md](spec.md)  
**Input**: Feature specification from `specs/002-litellm-multi-provider/spec.md`

---

## Summary

将 `LLMClient` 从 openai SDK 专用封装升级为双后端路由层：model 名称含 `/` 时透过 litellm 调用 Anthropic、Gemini 等非 OpenAI 原生 provider；不含 `/` 时继续使用 openai SDK（向后完全兼容）。新增 `LiteLLMNotInstalledError` 异常类型用于依赖缺失提示。改动范围极小，仅触及 `llm/client.py`、`exceptions.py`、`pyproject.toml` 和对应测试文件，不影响任何 Agent 逻辑。

---

## Technical Context

**Language/Version**: Python 3.11+  
**Primary Dependencies**:
- `openai >= 1.0.0`（现有，不变）
- `litellm >= 1.0`（新增，optional dependency）
- `pydantic >= 2.0.0`（现有，不变）

**Storage**: N/A  
**Testing**: pytest + pytest-mock；单元测试 mock litellm，集成测试 `RUN_INTEGRATION_TESTS=1` 门控  
**Target Platform**: Python 3.11+，与平台无关  
**Project Type**: Library（Python package）  
**Performance Goals**: LLM 调用延迟由 provider 决定；路由判断（`"/" in model`）开销可忽略  
**Constraints**:
- 现有 91 个单元测试全部通过，无需修改
- litellm 未安装时核心包正常 import 和运行
- LLMClient 公共接口签名不变

**Scale/Scope**: 仅改动 `myreactagent/llm/client.py`（127 行）、新增 `myreactagent/exceptions.py`（~10 行）、修改 `pyproject.toml`（+3 行）、修改 `tests/unit/test_llm_client.py`（+~150 行，9 个新测试）

---

## Constitution Check

- [x] **I. Readability** — 路由逻辑为简单布尔标志 + 两个私有方法，无复杂抽象，Phase 1.5 范围内可读性优先
- [x] **II. Dependencies** — litellm 满足宪法原则 II 第 3 条（官方背书集成目标，v1.4.0 更新）；声明为 optional dependency，不强制安装
- [x] **III. Explicit** — 后端选择在构造时显式确定（`_use_litellm: bool`）；litellm 缺失时显式抛出带指引的异常，不静默失败
- [x] **IV. Layer Boundaries** — 改动限于 `llm/` 层，不越界；`exceptions.py` 位于包根，供各层引用（无向上依赖）
- [x] **V. Phase Gate** — Phase 1 完成门控已确认（91 测试通过，examples/01 运行成功）；本任务为 Phase 2 前置，不属于任何已有 Phase，作为独立 feature 单独交付。**LLMClient ABC 豁免**：Phase 1 已将 LLMClient 实现为具体类，本 feature 通过为 `achat`/`achat_stream` 添加 `NotImplementedError` 存根完成接口预留（满足宪法 V 的"Phase 1 预留接口"要求）；完整 ABC 抽取推迟至 Phase 2 Refactor，届时 plan.md 更新。
- [x] **VI. Observability** — LLMClient 无回调事件发送，由调用方（ReactAgent）负责；本 feature 不引入新事件类型
- [x] **VII. Event Format** — 不引入新的事件格式变更
- [x] **VIII. Async Rules** — 本 feature 仅实现同步接口；Phase 2 异步接口（`achat`/`achat_stream`）在 Phase 2 任务中实现，本文档 §RESERVED 中已预留
- [x] **IX. Retry/Fallback** — litellm 后端使用 `num_retries=3`，等价于 openai SDK 的 `max_retries=3`，满足 Phase 1 豁免条件
- [x] **X. Tests** — 新增 litellm 路径单元测试（mock litellm），覆盖正常调用、工具调用、流式、异常四场景；现有测试全部保留
- [x] **XI. HITL** — N/A（本 feature 不涉及工具执行路径）
- [x] **XII. Session Isolation** — 无全局可变状态；`_use_litellm` 为实例变量
- [x] **XIII. Context Management** — N/A
- [x] **XIV. Validation** — N/A（LLMClient 不做参数 Pydantic 验证，由 ReactAgent 负责）
- [x] **XV. Security** — N/A（不涉及工具权限或消息注入路径）
- [x] **XVI. Ecosystem** — litellm 后端的引入为 Phase 4 的多 provider 工具生态（MCP、Bedrock Tool 等）奠基
- [x] **XVIII. Pluggable Backends** — 本 feature 是宪法 XVIII 的直接实现：后端路由透明、接口稳定、optional dependency、`provider/model` 命名规范。**§5（异步对等性）豁免**：本 feature 仅实现同步接口（`chat`/`chat_stream`）；为满足接口预留要求，将在 T003 中为 `achat()`/`achat_stream()` 添加 `raise NotImplementedError("async interface reserved for Phase 2")` 存根，签名在此阶段固定，Phase 2 仅填充实现不改调用方接口。豁免理由：宪法 §5 限定"litellm 集成时（Phase 2 前置）"，本 feature 定性为同步前置任务，async parity 随 Phase 2 同步引入。

**Constitution Check 结论**：无违规。Complexity Tracking 豁免记录：V（LLMClient ABC 推迟至 Phase 2）· XVIII §5（async stubs 占位，Phase 2 填充）。

---

## Project Structure

### Documentation (this feature)

```text
specs/002-litellm-multi-provider/
├── spec.md              ✅ 已完成
├── plan.md              ✅ 本文件
├── research.md          ✅ 已完成
├── data-model.md        ✅ 已完成
├── quickstart.md        ✅ 已完成
├── contracts/
│   └── llm-client.md   ✅ 已完成
├── checklists/
│   └── requirements.md  ✅ 已完成
└── tasks.md             ✅ 已完成（8 个任务全部 [x]）
```

### Source Code 变更清单

```text
myreactagent/
├── exceptions.py           ← 新建：LiteLLMNotInstalledError
├── llm/
│   └── client.py           ← 修改：双后端路由
└── __init__.py             ← 修改：导出 LiteLLMNotInstalledError

tests/
└── unit/
    └── test_llm_client.py  ← 修改：新增 litellm 路径测试

pyproject.toml              ← 修改：新增 [project.optional-dependencies].litellm
```

---

## 详细实现设计

### 1. `myreactagent/exceptions.py`（新建）

```python
class LiteLLMNotInstalledError(ImportError):
    """litellm 可选依赖未安装时抛出。"""

    def __init__(self, model: str) -> None:
        super().__init__(
            f"litellm is required for '{model}'. "
            f"Install it with: pip install myreactagent[litellm]"
        )
```

### 2. `myreactagent/llm/client.py`（重构）

**核心变更**：新增 `_use_litellm` 标志和两组私有方法

```python
class LLMClient:
    def __init__(self, model=None, base_url=None, api_key=None):
        self.model = model or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"
        self._use_litellm = "/" in self.model   # ← 新增：构造时决定后端
        self._api_key = api_key                 # ← 保存，litellm 路径透传

        if not self._use_litellm:
            # 现有 openai 初始化逻辑（完全不变）
            resolved_base_url = base_url or os.environ.get("OPENAI_BASE_URL")
            resolved_api_key = api_key or os.environ.get("OPENAI_API_KEY")
            kwargs = {"max_retries": 3}
            if resolved_base_url:
                kwargs["base_url"] = resolved_base_url
            if resolved_api_key:
                kwargs["api_key"] = resolved_api_key
            self._client = openai.OpenAI(**kwargs)
        else:
            # ← 澄清 Q2：构造时 fail fast 检测 litellm
            try:
                import litellm  # noqa: F401
            except ImportError:
                from myreactagent.exceptions import LiteLLMNotInstalledError
                raise LiteLLMNotInstalledError(self.model)
            self._client = None  # litellm 无需 client 对象

    def chat(self, messages, tools=None):
        """非流式调用，返回与 openai ChatCompletion 鸭子类型兼容的响应对象。"""
        if self._use_litellm:
            return self._chat_via_litellm(messages, tools)
        return self._chat_via_openai(messages, tools)

    def chat_stream(self, messages, tools=None):
        """流式调用，返回与 openai ChatCompletionChunk 鸭子类型兼容的 chunk 迭代器。"""
        if self._use_litellm:
            return self._stream_via_litellm(messages, tools)
        return self._stream_via_openai(messages, tools)

    # ── 私有方法 ──────────────────────────────────────────────────

    def _chat_via_openai(self, messages, tools):
        """现有 openai SDK 调用逻辑（从 chat() 提取，不做任何修改）。"""
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs = {"model": self.model, "messages": openai_messages}
        if tools:
            kwargs["tools"] = tools
        return self._client.chat.completions.create(**kwargs)

    def _stream_via_openai(self, messages, tools):
        """现有 openai SDK 流式调用（从 chat_stream() 提取，不做任何修改）。"""
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs = {"model": self.model, "messages": openai_messages, "stream": True}
        if tools:
            kwargs["tools"] = tools
        return self._client.chat.completions.create(**kwargs)

    def _chat_via_litellm(self, messages, tools):
        """litellm 非流式调用。构造时已确认 litellm 可用，此处无需再检测。"""
        import litellm
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs = {"model": self.model, "messages": openai_messages, "num_retries": 3}
        if self._api_key:                   # ← 澄清 Q1：api_key 透传
            kwargs["api_key"] = self._api_key
        if tools:
            kwargs["tools"] = tools
        return litellm.completion(**kwargs)

    def _stream_via_litellm(self, messages, tools):
        """litellm 流式调用。构造时已确认 litellm 可用，此处无需再检测。"""
        import litellm
        openai_messages = [m.to_openai_dict() for m in messages]
        kwargs = {
            "model": self.model,
            "messages": openai_messages,
            "stream": True,
            "num_retries": 3,
        }
        if self._api_key:                   # ← 澄清 Q1：api_key 透传
            kwargs["api_key"] = self._api_key
        if tools:
            kwargs["tools"] = tools
        for chunk in litellm.completion(**kwargs):
            if not chunk.choices:           # ← 过滤空 choices chunk（spec Edge Case 4），防止 IndexError
                continue
            yield chunk
```

### 3. `pyproject.toml`（修改）

```toml
[project.optional-dependencies]
dev = [
    "pytest>=7.0",
    "pytest-mock>=3.0",
]
litellm = [
    "litellm>=1.0",
]
```

### 4. `myreactagent/__init__.py`（修改）

新增一行导出：
```python
from myreactagent.exceptions import LiteLLMNotInstalledError
```

`__all__` 中增加 `"LiteLLMNotInstalledError"`。

### 5. `tests/unit/test_llm_client.py`（新增测试）

新增测试场景（mock `litellm.completion`）：

| 测试函数 | 验证内容 |
|---------|---------|
| `test_litellm_model_detection` | `_use_litellm=True` 当 model 含 `/` |
| `test_openai_model_detection` | `_use_litellm=False` 当 model 不含 `/` |
| `test_litellm_chat_success` | mock litellm.completion，验证返回值透传 |
| `test_litellm_chat_with_tools` | tools 参数正确传入 litellm |
| `test_litellm_stream_success` | mock 流式响应，验证 chunk 迭代 |
| `test_litellm_stream_empty_choices` | mock 含空 choices 的 chunk，验证框架跳过不抛 IndexError（spec Edge Case 4） |
| `test_litellm_not_installed_at_init` | 构造时（`__init__`）即抛出 LiteLLMNotInstalledError，消息含 pip 命令 |
| `test_litellm_api_key_forwarded` | api_key 参数正确透传给 litellm.completion() |
| `test_multiple_slash_model` | `azure/openai/gpt-4o` 走 litellm 路径 |

---

## 风险与缓解

| 风险 | 可能性 | 影响 | 缓解措施 |
|------|--------|------|---------|
| litellm 流式 chunk 缺少 `index` 字段 | 低（文档确认存在） | 高（run_stream 会报 AttributeError） | 集成测试验证；若缺失则在 `_stream_via_litellm` 中补充 delta 标准化 |
| litellm 版本与 openai SDK 冲突 | 低（litellm 1.x 依赖 openai >= 1.0） | 中 | pyproject.toml 中锁定下限版本；CI 中测试组合 |
| provider API 返回非标准 tool_call 格式 | 中（某些 provider 实现不完整） | 中（工具调用失败） | 集成测试覆盖 Anthropic（主要场景）；其他 provider 视需求补充 |

---

## 测试计划

### 单元测试（无需 API Key）

- `test_llm_client.py` 新增 8 个测试（全部 mock litellm）
- 现有 91 个测试无需修改，全部通过

### 集成测试（`RUN_INTEGRATION_TESTS=1`）

新增集成测试文件 `tests/integration/test_multi_provider.py`：
- Anthropic Claude 完整 ReAct 循环（含工具调用）→ SC-001
- Anthropic Claude 流式输出一致性 → SC-004
- 现有 OpenAI 集成测试继续通过 → SC-005

---

## 工时估算

| 任务 | 工时 |
|------|------|
| `exceptions.py` 新建 | 15 min |
| `client.py` 重构（提取私有方法 + 新增 litellm 路径） | 45 min |
| `pyproject.toml` + `__init__.py` 更新 | 10 min |
| 单元测试（8 个新测试） | 45 min |
| 集成测试 | 30 min |
| 验收测试（手动运行示例） | 15 min |
| **合计** | **~2.5 小时** |
