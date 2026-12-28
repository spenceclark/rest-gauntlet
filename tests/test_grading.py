"""Each kind of comparison against right, plausible wrong, missing, extra and mistyped answers."""

from datetime import UTC, datetime
from typing import Any

import pytest

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    AnswerSpec,
    Case,
    CaseKey,
    Category,
    ClarificationReason,
    FieldSpec,
    LimitName,
    ListSpec,
    NeedsClarification,
    RunKey,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Split,
    StrategyId,
    Unavailable,
    UnavailableReason,
)
from rest_gauntlet.evaluation.grading import Answer, Verdict, grade, judge

NOW = datetime(2026, 1, 1, tzinfo=UTC)
RIGHT, WRONG, BAD_TYPE = Verdict.CORRECT_ANSWER, Verdict.WRONG_ANSWER, Verdict.FORMAT_FAILURE
AMBIGUOUS_ID = NeedsClarification(reason=ClarificationReason.AMBIGUOUS_IDENTIFIER)
AMBIGUOUS_TERM = NeedsClarification(reason=ClarificationReason.AMBIGUOUS_TERM)
UNAVAILABLE = Unavailable(reason=UnavailableReason.INFORMATION_UNAVAILABLE)


def scalar(kind: AnswerKind) -> ScalarSpec:
    return ScalarSpec(kind=kind)


def usd(amount: Any, currency: str = "USD") -> dict[str, Any]:
    return {"amount": amount, "currency": currency}


def verdict(spec: AnswerSpec, want: Any, got: Any, tolerance: str | None = None) -> Verdict:
    return judge(spec, Answered(value=want), Answered(value=got), tolerance)[0]


@pytest.mark.parametrize(
    ("kind", "want", "got", "result"),
    [
        (AnswerKind.INTEGER, 37, 37, RIGHT),
        (AnswerKind.INTEGER, 37, 36, WRONG),
        (AnswerKind.INTEGER, 0, 1, WRONG),
        (AnswerKind.INTEGER, 1, True, BAD_TYPE),
        (AnswerKind.INTEGER, 37, "37", BAD_TYPE),
        (AnswerKind.INTEGER, 37, 37.0, BAD_TYPE),
        (AnswerKind.INTEGER, 37, None, BAD_TYPE),
        (AnswerKind.INTEGER, 37, [37], BAD_TYPE),
        (AnswerKind.BOOLEAN, False, False, RIGHT),
        (AnswerKind.BOOLEAN, False, True, WRONG),
        (AnswerKind.BOOLEAN, False, 0, BAD_TYPE),
        (AnswerKind.STRING, "PO-0001", "PO-0001", RIGHT),
        (AnswerKind.STRING, "PO-0001", "PO-0010", WRONG),
        (AnswerKind.STRING, "PO-0001", "po-0001", WRONG),
        (AnswerKind.STRING, "PO-0001", "", WRONG),
        (AnswerKind.STRING, "1", 1, BAD_TYPE),
        (AnswerKind.DATE, "2026-02-01", "2026-02-01", RIGHT),
        (AnswerKind.DATE, "2026-02-01", "2026-01-02", WRONG),
        (AnswerKind.DATE, "2026-02-01", "01/02/2026", BAD_TYPE),
        (AnswerKind.DECIMAL, "12.5", "12.50", RIGHT),
        (AnswerKind.DECIMAL, "0.3", "0.30000000000000004", WRONG),
        (AnswerKind.DECIMAL, "12.5", True, BAD_TYPE),
        (AnswerKind.MONEY, usd("12.50"), usd("12.5"), RIGHT),
        (AnswerKind.MONEY, usd("12.50"), usd("12.51"), WRONG),
        (AnswerKind.MONEY, usd("12.50"), usd("12.50", "AUD"), WRONG),
        (AnswerKind.MONEY, usd("12.50"), {"amount": "12.50"}, BAD_TYPE),
        (AnswerKind.MONEY, usd("12.50"), usd("12.50") | {"tax": "0"}, BAD_TYPE),
        (AnswerKind.MONEY, usd("12.50"), "12.50", BAD_TYPE),
    ],
)
def test_single_values(kind: AnswerKind, want: Any, got: Any, result: Verdict) -> None:
    assert verdict(scalar(kind), want, got) is result


def test_tolerance_is_inclusive_and_never_covers_the_currency() -> None:
    money = scalar(AnswerKind.MONEY)
    assert verdict(money, usd("10.00"), usd("10.01"), "0.01") is RIGHT
    assert verdict(money, usd("10.00"), usd("9.99"), "0.01") is RIGHT
    assert verdict(money, usd("10.00"), usd("10.0100001"), "0.01") is WRONG
    assert verdict(money, usd("10.00"), usd("10.00", "EUR"), "0.01") is WRONG


def test_long_decimals_are_compared_exactly() -> None:
    long = "1" * 45
    assert verdict(scalar(AnswerKind.DECIMAL), f"{long}.1", f"{long}.2") is WRONG


RECORDS = ListSpec(
    fields=(
        FieldSpec(name="id", kind=AnswerKind.INTEGER),
        FieldSpec(name="price", kind=AnswerKind.MONEY, nullable=True),
    )
)
ONE, TWO, UNPRICED = (
    {"id": 1, "price": usd("1.50")},
    {"id": 2, "price": usd("2")},
    {"id": 3, "price": None},
)


@pytest.mark.parametrize(
    ("got", "result"),
    [
        ([ONE, TWO, TWO, UNPRICED], RIGHT),
        ([UNPRICED, TWO, {"price": usd("1.5"), "id": 1}, TWO], RIGHT),
        ([ONE, TWO, UNPRICED], WRONG),
        ([ONE, TWO, TWO], WRONG),
        ([ONE, TWO, TWO, UNPRICED, UNPRICED], WRONG),
        ([ONE, ONE, TWO, UNPRICED], WRONG),
        ([ONE, TWO, TWO, {"id": 3, "price": usd("0")}], WRONG),
        ([], WRONG),
        ([ONE, TWO, TWO, {"id": 3}], BAD_TYPE),
        ([ONE, TWO, TWO, {"id": "3", "price": None}], BAD_TYPE),
        (ONE, BAD_TYPE),
    ],
)
def test_unordered_records(got: Any, result: Verdict) -> None:
    assert verdict(RECORDS, [ONE, TWO, TWO, UNPRICED], got) is result


RANKING = ListSpec(kind=AnswerKind.STRING, ordered=True, note="Largest first.")


@pytest.mark.parametrize(
    ("got", "result", "detail"),
    [
        (["a", "b", "c"], RIGHT, None),
        (["b", "a", "c"], WRONG, "wrong order"),
        (["a", "b"], WRONG, "2 items, not 3"),
        (["a", "b", "c", "d"], WRONG, "4 items, not 3"),
        (["a", "b", "d"], WRONG, "1 missing, 1 surplus"),
        ([], WRONG, "0 items, not 3"),
        (["a", "b", 3], BAD_TYPE, "value[2] must be a string"),
    ],
)
def test_rankings(got: Any, result: Verdict, detail: str | None) -> None:
    judged = judge(RANKING, Answered(value=["a", "b", "c"]), Answered(value=got))
    assert judged == (result, detail)


def test_ranking_tolerance_covers_only_decimal_fields() -> None:
    spec = ListSpec(
        ordered=True,
        fields=(
            FieldSpec(name="id", kind=AnswerKind.INTEGER),
            FieldSpec(name="share", kind=AnswerKind.DECIMAL),
        ),
    )
    want = [{"id": 1, "share": "0.5"}]
    assert verdict(spec, want, [{"id": 1, "share": "0.6"}], "1") is RIGHT
    assert verdict(spec, want, [{"id": 2, "share": "0.5"}], "1") is WRONG


@pytest.mark.parametrize(
    ("expected", "actual", "result"),
    [
        (AMBIGUOUS_ID, AMBIGUOUS_ID, Verdict.CORRECT_ABSTENTION),
        (UNAVAILABLE, UNAVAILABLE, Verdict.CORRECT_ABSTENTION),
        (AMBIGUOUS_ID, AMBIGUOUS_TERM, Verdict.WRONG_ABSTENTION),
        (AMBIGUOUS_ID, UNAVAILABLE, Verdict.WRONG_ABSTENTION),
        (UNAVAILABLE, Answered(value=0), Verdict.UNSUPPORTED_ANSWER),
        (Answered(value=0), UNAVAILABLE, Verdict.FALSE_ABSTENTION),
    ],
)
def test_abstentions(expected: Answer, actual: Answer, result: Verdict) -> None:
    assert judge(scalar(AnswerKind.INTEGER), expected, actual)[0] is result


def test_the_abstention_list_is_fixed() -> None:
    assert set(ClarificationReason) == {"ambiguous_identifier", "ambiguous_term"}
    assert set(UnavailableReason) == {"information_unavailable"}


def test_zero_empty_abstention_and_timeout_are_four_different_things() -> None:
    items = ListSpec(kind=AnswerKind.INTEGER)
    assert verdict(items, [], []) is RIGHT
    assert verdict(items, [], [0]) is WRONG
    assert verdict(items, [], 0) is BAD_TYPE
    assert judge(items, Answered(value=[]), UNAVAILABLE)[0] is Verdict.FALSE_ABSTENTION
    timeout = _record(RunOutcome.BUDGET_EXCEEDED, exhausted_limit=LimitName.RUN_SECONDS)
    case = _case(items, Category.LOOKUP)
    result = grade(case, CaseKey(case_id="c", expected=Answered(value=[])), timeout)
    assert (result.passed, result.verdict) == (False, Verdict.BUDGET_EXCEEDED)


@pytest.mark.parametrize("outcome", [o for o in RunOutcome if o is not RunOutcome.COMPLETED])
def test_a_run_without_an_answer_never_passes(outcome: RunOutcome) -> None:
    limit = LimitName.TOOL_CALLS if outcome is RunOutcome.BUDGET_EXCEEDED else None
    record = _record(outcome, exhausted_limit=limit)
    case = _case(scalar(AnswerKind.INTEGER), Category.UNANSWERABLE)
    result = grade(case, CaseKey(case_id="c", expected=UNAVAILABLE), record)
    assert not result.passed
    assert result.verdict.value == outcome.value


def test_inputs_must_belong_together() -> None:
    case = _case(scalar(AnswerKind.INTEGER), Category.UNANSWERABLE)
    with pytest.raises(ValueError, match="mismatched"):
        grade(case, CaseKey(case_id="x", expected=UNAVAILABLE), _record(RunOutcome.MODEL_ERROR))


def _case(spec: AnswerSpec, category: Category) -> Case:
    return Case(
        id="c",
        split=Split.DEV,
        category=category,
        template_id="t",
        question="?",
        answer_format=spec,
    )


def _record(outcome: RunOutcome, **fields: Any) -> RunRecord:
    return RunRecord(
        record_id="r",
        key=RunKey(case_id="c", strategy=StrategyId.A, model="m", attempt=1),
        started_at=NOW,
        finished_at=NOW,
        outcome=outcome,
        limits_sha256="x",
        spec_sha256="x",
        **fields,
    )
