# LLMClient 接口契约（Phase 2 扩展）

**文件**: `myreactagent/llm/client.py`  
**变更类型**: 扩展（不破坏现有同步接口）

---

## 新增接口

### achat()

```python
async def achat(
    self,
    messages: list[Message],
    tools: list[dict] | None = None,
) -> Any:
    """异步非流式调用，返回与 openai ChatCompletion 鸭子类型兼容的响应对象。"""
```

**行为约束**:
- 返回值与 `chat()` 完全等价（同一 response schema）
- openai 后端：使用懒加载的 `AsyncOpenAI` 客户端
- litellm 后端：使用 `litellm.acompletion()`
- 必须 `await`，不得阻塞 event loop
- 错误处理：API 异常原样透传（由调用方或重试层处理）

---

### achat_stream()

```python
async def achat_stream(
    self,
    messages: list[Message],
    tools: list[dict] | None = None,
) -> AsyncIterator[Any]:
    """异步流式调用，返回异步 chunk 迭代器。"""
```

**行为约束**:
- 实现为 `async def ... yield` 的 async generator（非 return AsyncIterator）
- 每个 chunk 与 `chat_stream()` 返回的 chunk 格式相同（鸭子类型兼容）
- litellm 流式需过滤 `choices=[]` 的 sentinel chunk
- 调用方通过 `async for chunk in client.achat_stream(...)` 消费
- 提前取消（调用方 break）：由 Python async generator `aclose()` 机制自动关闭底层连接

---

## 不变接口

```python
def chat(self, messages, tools=None) -> Any          # 不变
def chat_stream(self, messages, tools=None) -> Iterator[Any]  # 不变
```

---

## 后端选择规则（不变）

| model 格式 | 后端 | 示例 |
|-----------|------|------|
| 不含 `/` | openai SDK | `gpt-4o-mini` |
| 含 `/` | litellm | `anthropic/claude-opus-4-7` |
