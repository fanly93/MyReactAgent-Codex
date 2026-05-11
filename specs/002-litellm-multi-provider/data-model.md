# Data Model: LiteLLM 多 Provider 模型后端接入

**Feature**: 002-litellm-multi-provider  
**Date**: 2026-05-11

---

## 概述

本 feature 不引入新的持久化数据实体。唯一的模型层变化是：

1. **新增异常类型** `LiteLLMNotInstalledError`（`myreactagent/exceptions.py`）
2. **LLMClient 内部状态扩展**：新增 `_use_litellm: bool` 实例属性

---

## 新增：LiteLLMNotInstalledError

**位置**: `myreactagent/exceptions.py`  
**继承**: `ImportError`

| 属性 | 类型 | 说明 |
|------|------|------|
| `message` | `str` | 包含触发模型名称和 pip 安装命令的错误描述 |

**消息格式**：
```
litellm is required for '{model}'. Install it with: pip install myreactagent[litellm]
```

**设计说明**：
- 继承 `ImportError` 而非 `RuntimeError`，语义上准确反映"缺少可选依赖"的本质
- 调用方可精确捕获 `LiteLLMNotInstalledError`，也可宽泛捕获 `ImportError`

---

## LLMClient 内部状态变化

**位置**: `myreactagent/llm/client.py`

| 属性（新增） | 类型 | 设置时机 | 说明 |
|------------|------|---------|------|
| `_use_litellm` | `bool` | `__init__()` | `"/" in self.model` 时为 `True`，全局不变 |

**现有属性（无变化）**：

| 属性 | 类型 | 说明 |
|------|------|------|
| `model` | `str` | 完整 model 名称（含或不含 provider 前缀） |
| `_client` | `openai.OpenAI \| None` | openai 后端时初始化，litellm 后端时为 `None` |

---

## 后端路由规则

```
model 名称 ──┬── 含 "/" ──→ litellm 后端（_use_litellm=True，_client=None）
             └── 不含 "/" ──→ openai SDK 后端（_use_litellm=False，_client=openai.OpenAI(...)）
```

此路由规则在构造时确定，运行时不变。
