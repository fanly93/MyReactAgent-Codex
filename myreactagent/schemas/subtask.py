from __future__ import annotations

from pydantic import BaseModel, model_validator


class SubTaskResult(BaseModel):
    """OrchestratorAgent 子任务执行结果。"""

    agent_id: str
    task: str
    output: str | None = None      # success=True 时有值
    success: bool
    error: str | None = None       # success=False 时有值

    @model_validator(mode="after")
    def _validate_state(self) -> "SubTaskResult":
        if self.success and self.output is None:
            raise ValueError("output must be set when success=True")
        if not self.success and self.error is None:
            raise ValueError("error must be set when success=False")
        return self
