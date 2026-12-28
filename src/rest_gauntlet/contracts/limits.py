import hashlib
import tomllib
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from ._base import Contract


class LimitName(StrEnum):
    """Limits that end a run when exhausted."""

    RUN_SECONDS = "run_seconds"
    MODEL_REQUESTS = "model_requests"
    TOOL_CALLS = "tool_calls"
    TARGET_REQUESTS = "target_requests"
    TARGET_SECONDS = "target_seconds"


class Limits(Contract):
    """One shared set for every model and strategy. See config/limits.toml."""

    run_seconds: float = Field(gt=0)
    model_requests: int = Field(gt=0)
    tool_calls: int = Field(gt=0)
    target_requests: int = Field(gt=0)
    target_seconds: float = Field(gt=0)
    target_request_seconds: float = Field(gt=0)
    target_parallel: int = Field(gt=0)
    response_chars: int = Field(gt=0)
    format_repairs: int = Field(ge=0)
    provider_retries: int = Field(ge=0)

    @classmethod
    def load(cls, path: Path) -> Limits:
        return cls.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class BudgetExceeded(Exception):
    """A per-run limit is exhausted. Ends the run; adapters must not swallow it."""

    def __init__(self, limit: LimitName) -> None:
        super().__init__(f"run limit exhausted: {limit}")
        self.limit = limit
