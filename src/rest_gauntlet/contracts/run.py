from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import Field, model_validator

from ._base import Contract
from .answer import FinalAnswer
from .case import Case
from .gateway import GatewayEvent
from .ids import RunKey
from .limits import LimitName
from .model import ModelConfig
from .strategy import Strategy
from .usage import UsageRecord


class RunOutcome(StrEnum):
    """How the run ended. Says nothing about whether the answer is right."""

    COMPLETED = "completed"
    FORMAT_FAILURE = "format_failure"
    BUDGET_EXCEEDED = "budget_exceeded"
    MODEL_ERROR = "model_error"
    INFRASTRUCTURE_ERROR = "infrastructure_error"


class ToolCallRecord(Contract):
    name: str
    arguments: str
    result: str | None = None
    failed: bool = False


class RunRecord(Contract):
    """Everything needed to regrade and cost a run without calling a model again."""

    schema_version: Literal[1] = 1
    record_id: str = Field(min_length=1, description="Unique per execution, unlike key")
    key: RunKey
    started_at: datetime
    finished_at: datetime
    outcome: RunOutcome
    exhausted_limit: LimitName | None = None
    error: str | None = None
    final_text: str | None = None
    answer: FinalAnswer | None = None
    format_repairs: int = Field(default=0, ge=0)
    usage: tuple[UsageRecord, ...] = ()
    tool_calls: tuple[ToolCallRecord, ...] = ()
    gateway_events: tuple[GatewayEvent, ...] = ()
    paced_seconds: float = Field(
        default=0, ge=0, description="Waiting to stay under a token limit. Not part of its time"
    )
    limits_sha256: str
    spec_sha256: str
    replaces: str | None = Field(
        default=None, description="record_id of the infrastructure failure this run replaces"
    )

    @model_validator(mode="after")
    def _consistent(self) -> RunRecord:
        if (self.outcome is RunOutcome.COMPLETED) != (self.answer is not None):
            raise ValueError("answer is set exactly when the run completed")
        if (self.outcome is RunOutcome.BUDGET_EXCEEDED) != (self.exhausted_limit is not None):
            raise ValueError("exhausted_limit is set exactly when a budget ended the run")
        return self


class RunLoop(Protocol):
    """Runs one attempt. Returns a record for every ending, including failures."""

    async def run(
        self, *, case: Case, strategy: Strategy, model: ModelConfig, attempt: int
    ) -> RunRecord: ...
