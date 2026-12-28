"""The Pydantic Evals view of a graded case set. It scores with the same code as regrading."""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic_evals import Case as EvalsCase
from pydantic_evals import Dataset
from pydantic_evals.evaluators import (
    EvaluationReason,
    Evaluator,
    EvaluatorContext,
    EvaluatorOutput,
)

from rest_gauntlet.contracts import (
    Answered,
    Case,
    CaseKey,
    NeedsClarification,
    RunRecord,
    Unavailable,
)

from .grading import grade
from .keys import key_problems

type Output = RunRecord | Answered | NeedsClarification | Unavailable
"""The task returns a RunRecord. The expected output is a final answer."""


@dataclass(repr=False)
class MatchesKey(Evaluator[Case, Output, None]):
    """Compares a run with the expected answer, using the case's own answer format."""

    tolerance: str | None = None

    def evaluate(self, ctx: EvaluatorContext[Case, Output, None]) -> EvaluatorOutput:
        if not isinstance(ctx.output, RunRecord):
            raise TypeError("the task must return a RunRecord")
        if ctx.expected_output is None or isinstance(ctx.expected_output, RunRecord):
            raise TypeError("the expected output must be a final answer")
        key = CaseKey(case_id=ctx.inputs.id, expected=ctx.expected_output, tolerance=self.tolerance)
        result = grade(ctx.inputs, key, ctx.output)
        return {
            "passed": EvaluationReason(result.passed, result.detail),
            "verdict": result.verdict.value,
        }


def build_dataset(
    name: str, cases: Sequence[Case], keys: Sequence[CaseKey]
) -> Dataset[Case, Output, None]:
    """Join questions and answers. Reload a saved one with custom_evaluator_types=[MatchesKey]."""
    if problems := key_problems(cases, keys):
        raise ValueError("\n".join(problems))
    by_id = {key.case_id: key for key in keys}
    return Dataset[Case, Output, None](
        name=name,
        cases=[
            EvalsCase(
                name=case.id,
                inputs=case,
                expected_output=by_id[case.id].expected,
                evaluators=[MatchesKey(by_id[case.id].tolerance)],
            )
            for case in cases
        ],
    )
