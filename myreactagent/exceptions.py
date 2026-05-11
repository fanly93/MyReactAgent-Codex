class LiteLLMNotInstalledError(ImportError):
    """litellm 可选依赖未安装时抛出。"""

    def __init__(self, model: str) -> None:
        super().__init__(
            f"litellm is required for '{model}'. "
            f"Install it with: pip install myreactagent[litellm]"
        )


class AllSubAgentsFailed(RuntimeError):
    """OrchestratorAgent 所有子 Agent 均执行失败时抛出。"""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(
            f"All {len(errors)} sub-agent(s) failed: {errors}"
        )


class OrchestratorDepthError(RuntimeError):
    """OrchestratorAgent 嵌套深度超过 max_depth 时抛出。"""

    def __init__(self, depth: int, max_depth: int) -> None:
        self.depth = depth
        self.max_depth = max_depth
        super().__init__(
            f"OrchestratorAgent nesting depth {depth} exceeds max_depth={max_depth}"
        )
