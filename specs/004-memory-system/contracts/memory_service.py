"""
Interface Contract: BaseMemoryService
======================================
MyReactAgent Phase 3 — 长期记忆服务公共接口契约

这是 Python ABC 形式的接口文档，不含实现代码。
所有实现类（InMemoryMemoryService、ChromaMemoryService）MUST 实现所有 @abstractmethod 方法。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


# ── 数据模型 ────────────────────────────────────────────────────────────────


class MemoryEntry(BaseModel):
    """
    长期记忆条目。
    正式实现位置：myreactagent/schemas/memory.py。
    所有实现类 MUST 返回该 Pydantic v2 模型或其兼容子类。
    """
    content: str
    user_id: str = Field(..., description="所属用户（强制隔离键，不得为空）")
    session_id: str = Field(..., description="来源会话（对应 ReactAgent.run() 的 run_id）")
    id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("user_id", "session_id")
    @classmethod
    def must_not_be_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("user_id and session_id must not be empty")
        return value


# ── 抽象接口 ────────────────────────────────────────────────────────────────


class BaseMemoryService(ABC):
    """
    长期记忆服务抽象基类。

    设计原则（参照 Google ADK BaseMemoryService + hermes-agent MemoryProvider）：
    1. 所有方法为 async（宪法 VIII：Phase 3+ I/O-bound 操作必须异步）
    2. search() MUST 强制 user_id 过滤，禁止跨用户数据泄漏（FR-011）
    3. 所有操作 MUST 在内部捕获外部服务异常，失败时 warning + 返回空结果（FR-007b）
    4. 具体实现通过 ReactAgent 构造参数注入，不依赖全局注册（宪法 III 显式原则）
    """

    @abstractmethod
    async def add_session(
        self,
        session_id: str,
        user_id: str,
        messages: list,           # list[Message]，避免循环导入
    ) -> None:
        """
        将一次 ReactAgent.run() 的消息归档到长期记忆。

        契约：
        - session_id 和 user_id 不得为空字符串
        - messages 为空时静默跳过（不报错）
        - 外部服务失败时 warning + 静默跳过（不抛出异常）
        - 实现类负责将 messages 序列化为 MemoryEntry.content
        - session_id 不要求唯一；相同 session_id 多次归档时追加而非覆盖
        """
        ...

    @abstractmethod
    async def search(
        self,
        *,
        user_id: str,
        query: str,
        top_k: int = 3,
    ) -> list[MemoryEntry]:
        """
        检索与 query 语义相关的记忆条目。

        契约：
        - MUST 只返回 user_id 匹配的条目（安全边界）
        - user_id 无记录时返回 []（不报错）
        - 外部服务失败时 warning + 返回 []（非致命，参照 hermes-agent 模式）
        - 返回结果按相关度倒序排列（向量实现）或按 timestamp 倒序（关键词实现）
        - top_k ≤ 0 时返回 []
        """
        ...

    @abstractmethod
    async def delete(
        self,
        *,
        user_id: str,
        session_id: str | None = None,
    ) -> None:
        """
        删除记忆（GDPR 合规接口）。

        契约：
        - session_id=None：删除该用户所有记忆
        - session_id 非 None：仅删除该会话的记忆
        - 所有 Phase 3 内置实现类 MUST 覆盖该方法
        - 外部服务失败时 warning + 静默跳过
        - session_id 不属于该 user_id 时静默跳过（不抛出异常，不返回错误）
        """
        ...
