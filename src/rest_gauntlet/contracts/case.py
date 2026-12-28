"""Benchmark cases. The public case and the private answer are separate types and files."""

from enum import StrEnum

from pydantic import Field

from ._base import Contract
from .answer import AnswerSpec, FinalAnswer, describe_answer_format
from .ids import Split


class Category(StrEnum):
    LOOKUP = "lookup_and_filtering"
    AMBIGUOUS = "ambiguous_identifiers_and_terms"
    RELATIONSHIPS = "relationships"
    PAGINATION = "pagination_and_fan_out"
    AGGREGATION = "aggregation_units_and_inventory"
    MIXED = "mixed_multi_step"
    UNANSWERABLE = "cannot_be_answered"


class Case(Contract):
    """What the harness may load. Only `prompt()` is shown to the agent."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    split: Split
    category: Category
    template_id: str = Field(min_length=1, description="Must not appear in both splits")
    question: str = Field(min_length=1)
    answer_format: AnswerSpec

    def prompt(self) -> str:
        return f"{self.question}\n\n{describe_answer_format(self.answer_format)}"


class ReferenceRequest(Contract):
    path: str
    query: dict[str, str | int | bool] = Field(default_factory=dict)


class CaseKey(Contract):
    """Private ground truth. Never load this in a process that serves an agent."""

    case_id: str
    expected: FinalAnswer
    sql: str | None = None
    tolerance: str | None = Field(default=None, description="Decimal string, declared in advance")
    reference_requests: tuple[ReferenceRequest, ...] = ()
    reference_seconds: float | None = Field(default=None, ge=0)
