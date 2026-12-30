from enum import StrEnum

from pydantic import Field

from ._base import Contract


class StrategyId(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"
    F = "F"
    # Exploratory, and added after the scored run. See docs/code-mode-full-responses.md.
    F2 = "F2"
    # Exploratory, with the whole API document. See docs/full-spec-head-to-head.md.
    A_ALL = "A-ALL"
    F_ALL = "F-ALL"


class Split(StrEnum):
    DEV = "dev"
    SCORED = "scored"


class RunKey(Contract):
    """Identifies one scheduled attempt."""

    case_id: str = Field(min_length=1)
    strategy: StrategyId
    model: str = Field(min_length=1, description="ModelConfig.key")
    attempt: int = Field(ge=1)

    def __str__(self) -> str:
        return f"{self.case_id}/{self.strategy}/{self.model}/{self.attempt}"
