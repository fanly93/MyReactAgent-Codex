class LiteLLMNotInstalledError(ImportError):
    """litellm 可选依赖未安装时抛出。"""

    def __init__(self, model: str) -> None:
        super().__init__(
            f"litellm is required for '{model}'. "
            f"Install it with: pip install myreactagent[litellm]"
        )
