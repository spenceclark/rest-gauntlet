"""Deterministic scoring. The answer format decides how values are compared.

Scores depend only on the case, its key and the stored run record. The route the agent
took has no effect.
"""

from collections import Counter
from collections.abc import Hashable
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from pydantic import JsonValue

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    CaseKey,
    FormatError,
    ListSpec,
    NeedsClarification,
    RunKey,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Unavailable,
    parse_answer,
)
from rest_gauntlet.contracts._base import Contract

type Answer = Answered | NeedsClarification | Unavailable
type Spec = ScalarSpec | ListSpec


class Verdict(StrEnum):
    CORRECT_ANSWER = "correct_answer"
    CORRECT_ABSTENTION = "correct_abstention"
    WRONG_ANSWER = "wrong_answer"
    """Answerable, but the value is wrong."""
    UNSUPPORTED_ANSWER = "unsupported_answer"
    """Gave a value when the question cannot be answered as asked."""
    FALSE_ABSTENTION = "false_abstention"
    """Abstained on an answerable question."""
    WRONG_ABSTENTION = "wrong_abstention"
    """Rightly abstained, but with the wrong status or reason."""
    FORMAT_FAILURE = "format_failure"
    BUDGET_EXCEEDED = "budget_exceeded"
    MODEL_ERROR = "model_error"
    INFRASTRUCTURE_ERROR = "infrastructure_error"

    @property
    def passed(self) -> bool:
        return self in (Verdict.CORRECT_ANSWER, Verdict.CORRECT_ABSTENTION)


_ENDINGS = {
    RunOutcome.FORMAT_FAILURE: Verdict.FORMAT_FAILURE,
    RunOutcome.BUDGET_EXCEEDED: Verdict.BUDGET_EXCEEDED,
    RunOutcome.MODEL_ERROR: Verdict.MODEL_ERROR,
    RunOutcome.INFRASTRUCTURE_ERROR: Verdict.INFRASTRUCTURE_ERROR,
}


class Grade(Contract):
    record_id: str
    key: RunKey
    passed: bool
    verdict: Verdict
    detail: str | None = None
    superseded_by: str | None = None
    """record_id of the replacement. Count this run's cost, but not its score."""


def grade(case: Case, key: CaseKey, record: RunRecord) -> Grade:
    """Raises ValueError only if the inputs do not belong together or the key is invalid."""
    if not case.id == key.case_id == record.key.case_id:
        raise ValueError(
            f"mismatched inputs: case {case.id}, key {key.case_id}, record {record.key.case_id}"
        )
    if record.answer is None:
        verdict, detail = _ENDINGS[record.outcome], record.error
    else:
        verdict, detail = judge(case.answer_format, key.expected, record.answer, key.tolerance)
    return Grade(
        record_id=record.record_id,
        key=record.key,
        passed=verdict.passed,
        verdict=verdict,
        detail=detail,
    )


def normalise(answer: Answered, spec: Spec) -> JsonValue:
    """The value in the exact form the run loop's parser gives. Raises FormatError."""
    parsed = parse_answer(answer.model_dump_json(), spec)
    assert isinstance(parsed, Answered)
    return parsed.value


def judge(
    spec: Spec, expected: Answer, actual: Answer, tolerance: str | None = None
) -> tuple[Verdict, str | None]:
    if not isinstance(expected, Answered):
        if isinstance(actual, Answered):
            return Verdict.UNSUPPORTED_ANSWER, None
        if actual == expected:
            return Verdict.CORRECT_ABSTENTION, None
        return Verdict.WRONG_ABSTENTION, f"gave {actual.status}/{actual.reason}"
    if not isinstance(actual, Answered):
        return Verdict.FALSE_ABSTENTION, f"gave {actual.status}/{actual.reason}"
    want = normalise(expected, spec)
    try:
        got = normalise(actual, spec)
    except FormatError as error:
        return Verdict.FORMAT_FAILURE, str(error)
    problem = _difference(spec, want, got, Fraction(tolerance or 0))
    return (Verdict.WRONG_ANSWER, problem) if problem else (Verdict.CORRECT_ANSWER, None)


def _difference(spec: Spec, want: JsonValue, got: JsonValue, tolerance: Fraction) -> str | None:
    """Why two normalised values differ, or None if they match."""
    if isinstance(spec, ScalarSpec):
        return (
            None
            if _same(_scalar(want, spec.kind), _scalar(got, spec.kind), tolerance)
            else ("wrong value")
        )
    assert isinstance(want, list)
    assert isinstance(got, list)
    wanted = [_item(item, spec) for item in want]
    given = [_item(item, spec) for item in got]
    missing = (Counter(wanted) - Counter(given)).total()
    surplus = (Counter(given) - Counter(wanted)).total()
    if not spec.ordered:
        return f"{missing} missing, {surplus} surplus" if missing or surplus else None
    if len(wanted) != len(given):
        return f"{len(given)} items, not {len(wanted)}"
    if all(_same(w, g, tolerance) for w, g in zip(wanted, given, strict=True)):
        return None
    return f"{missing} missing, {surplus} surplus" if missing or surplus else "wrong order"


def _item(value: JsonValue, spec: ListSpec) -> tuple[Hashable, ...]:
    if not spec.fields:
        assert spec.kind is not None
        return _scalar(value, spec.kind)
    assert isinstance(value, dict)
    return tuple(part for f in spec.fields for part in _scalar(value[f.name], f.kind))


def _scalar(value: JsonValue, kind: AnswerKind) -> tuple[Hashable, ...]:
    """A comparable form. Only decimal quantities become Decimal, so only they get a tolerance."""
    if value is None:
        return (None, None) if kind is AnswerKind.MONEY else (None,)
    if kind is AnswerKind.DECIMAL:
        return (Decimal(str(value)),)
    if kind is AnswerKind.MONEY:
        assert isinstance(value, dict)
        return Decimal(str(value["amount"])), str(value["currency"])
    assert isinstance(value, str | int)
    return (value,)


def _same(want: tuple[Hashable, ...], got: tuple[Hashable, ...], tolerance: Fraction) -> bool:
    return all(
        # Fraction, because Decimal subtraction rounds to the context precision.
        abs(Fraction(w) - Fraction(g)) <= tolerance
        if isinstance(w, Decimal) and isinstance(g, Decimal)
        else w == g
        for w, g in zip(want, got, strict=True)
    )
