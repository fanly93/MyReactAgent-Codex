"""
Interface Contract: TokenCounter
==================================
MyReactAgent Phase 3 — Token 计数器公共接口契约

TokenCounter 为 ConversationMemory 和 ToolRegistry 提供精确 token 计量。
"""

from __future__ import annotations


class TokenCounter:
    """
    Token 精确计数器（tiktoken 封装）。

    契约：
    - 若 tiktoken 未安装，回退到 len(text) // 3 估算，并在初始化时 warning 一次
    - count_message() 含 OpenAI 格式的 per-message overhead（约 4 tokens）
    - 所有方法为同步（token 计量为 CPU 操作，无 I/O）
    """

    def __init__(self, model: str = "gpt-4o") -> None:
        """
        初始化计数器。

        Args:
            model: 模型名称，用于选择 tiktoken 编码器。
                   未知模型自动回退到 cl100k_base。
        """
        ...

    def count(self, text: str) -> int:
        """
        计量单段纯文本的 token 数。

        Args:
            text: 任意文本字符串

        Returns:
            token 数（整数）。tiktoken 不可用时返回 len(text) // 3。
        """
        ...

    def count_message(self, message) -> int:  # message: Message
        """
        计量单条消息的 token 数（含 role、content、tool_calls 等字段）。

        包含 OpenAI API 格式的每条消息固定 overhead（约 4 tokens）。
        tool_calls 字段按 JSON 序列化内容计量。

        Returns:
            该消息消耗的估算 token 数。
        """
        ...

    def count_messages(self, messages: list) -> int:  # messages: list[Message]
        """
        计量消息列表的总 token 数（含请求 overhead）。

        包含 OpenAI API 请求的固定 overhead（约 3 tokens，用于 <im_start>assistant）。

        Returns:
            消息列表总 token 数。
        """
        ...

    def truncate_to_tokens(
        self,
        text: str,
        max_tokens: int,
        keep_head: bool = True,
    ) -> tuple[str, bool]:
        """
        将文本截断到不超过 max_tokens 个 token。

        Args:
            text: 待截断文本
            max_tokens: 最大 token 数
            keep_head: True 保留头部（默认），False 保留尾部

        Returns:
            (截断后文本, 是否发生了截断)
        """
        ...
