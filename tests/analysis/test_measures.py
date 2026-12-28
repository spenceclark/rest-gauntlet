"""Hand-computed expectations for each table."""

from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction

import pytest

from rest_gauntlet.analysis.measures import (
    Cell,
    Comparison,
    Spread,
    Total,
    build_cells,
    compare,
    spread,
)
from rest_gauntlet.contracts import (
    Category,
    GatewayOutcome,
    LimitName,
    RunKey,
    RunOutcome,
    RunRecord,
    StrategyId,
)

from .synthetic import (
    ABSTAIN,
    OTHER_REASON,
    RIGHT,
    WRONG,
    case,
    event,
    failed_usage,
    record,
    study,
    usage,
)

Q1, Q2 = case("q1"), case("q2")
NO_ANSWER = case("none", Category.UNANSWERABLE)
OUTAGE = RunOutcome.INFRASTRUCTURE_ERROR
A, B = StrategyId.A, StrategyId.B


def one_cell(records: Sequence[RunRecord], unrecorded: Sequence[RunKey] = ()) -> Cell:
    [cell] = build_cells(study([Q1, Q2, NO_ANSWER], records, unrecorded=unrecorded))
    return cell


def pair(records: Sequence[RunRecord], *, answerable_only: bool = False) -> Comparison:
    data = study([Q1, Q2, NO_ANSWER], records)
    [found] = [c for c in compare(data, build_cells(data)) if c.answerable_only is answerable_only]
    return found


def test_each_verdict_lands_in_the_right_rate() -> None:
    cell = one_cell(
        [
            record("q1", RIGHT, attempt=1),
            record("q1", WRONG, attempt=2),
            record("q1", ABSTAIN, attempt=3),
            record("q2", LimitName.TOOL_CALLS, attempt=1),
            record("q2", RunOutcome.MODEL_ERROR, attempt=2),
            record("q2", RunOutcome.FORMAT_FAILURE, attempt=3),
            record("none", ABSTAIN, attempt=1),
            record("none", OTHER_REASON, attempt=2),
            record("none", WRONG, attempt=3),
        ]
    )
    assert (cell.scored, cell.answerable, cell.unanswerable) == (9, 6, 3)
    assert cell.passes == 2
    assert cell.incorrect_assertions == 2
    assert set(cell.verdicts.values()) == {1}
    assert len(cell.verdicts) == 9
    assert cell.limit_hits == {LimitName.TOOL_CALLS: 1}
    assert cell.by_category == {Category.LOOKUP: (1, 6), Category.UNANSWERABLE: (1, 3)}


def test_a_replaced_outage_costs_money_but_is_not_scored() -> None:
    cell = one_cell(
        [
            record("q1", OUTAGE, name="old", seconds=99, events=[event(body_bytes=5)]),
            record("q1", RIGHT, name="new", replaces="old", seconds=10),
        ]
    )
    assert (cell.scored, cell.passes, cell.replaced, cell.outages) == (1, 1, 1, 0)
    assert cell.spend == Total(Decimal("0.006"), 2, 2)
    assert cell.outage_spend == Total(Decimal("0.003"), 1, 1)
    assert cell.tokens["output_tokens"].known == 200
    assert cell.cost_per_correct == Decimal("0.006")
    assert [load.run_seconds for load in cell.loads] == [10]
    assert cell.loads[0].payload_bytes == 0


def test_outages_and_missing_attempts_are_not_failures() -> None:
    absent = RunKey(case_id="q2", strategy=A, model="direct", attempt=1)
    cell = one_cell([record("q1", RIGHT), record("none", OUTAGE)], [absent])
    assert (cell.scheduled, cell.scored, cell.outages, cell.missing) == (3, 1, 1, 1)
    assert cell.passes == 1
    assert cell.consistency == {"all": 1, "incomplete": 2}


def test_consistency_needs_every_attempt() -> None:
    cell = one_cell(
        [
            *(record("q1", RIGHT, attempt=n) for n in (1, 2, 3)),
            *(record("q2", RIGHT if n == 1 else WRONG, attempt=n) for n in (1, 2, 3)),
            *(record("none", WRONG, attempt=n) for n in (1, 2, 3)),
        ]
    )
    assert cell.consistency == {"all": 1, "some": 1, "none": 1}


def test_the_three_costs_stay_apart() -> None:
    cell = one_cell(
        [
            record(
                "q1",
                usages=[
                    usage(),
                    usage(provider_cost=Decimal("0.5"), provider_cost_currency="USD"),
                ],
            )
        ]
    )
    assert cell.provider_cost == Total(Decimal("0.5"), 1, 2)
    assert cell.estimated_cost == Total(Decimal("0.006"), 2, 2)
    assert cell.uncached_equivalent == Total(Decimal("0.024"), 2, 2)
    # The provider's figure where there is one, the estimate for the other request.
    assert cell.spend == Total(Decimal("0.503"), 2, 2)


def test_unknown_counts_are_reported_and_never_become_zero() -> None:
    cell = one_cell(
        [record("q1", usages=[usage(), usage(cache_read_tokens=None), failed_usage("ReadTimeout")])]
    )
    assert cell.tokens["cache_read_tokens"] == Total(10_000, 1, 3)
    assert cell.tokens["output_tokens"] == Total(200, 2, 3)
    assert cell.tokens["reasoning_tokens"] == Total(0, 0, 3)
    assert cell.spend == Total(Decimal("0.003"), 1, 3)


def test_a_rejected_request_is_free_but_an_unread_response_is_unknown() -> None:
    refused = failed_usage("HTTP 429: slow down")
    assert one_cell([record("q1", usages=[refused, usage()])]).spend.complete
    unread = failed_usage("HTTP 200, response not read. ReadError")
    assert not one_cell([record("q1", usages=[unread, usage()])]).spend.complete


def test_no_passes_leaves_cost_per_correct_undefined() -> None:
    assert one_cell([record("q1", WRONG)]).cost_per_correct is None


def test_another_currency_is_refused() -> None:
    odd = usage(provider_cost=Decimal(1), provider_cost_currency="EUR")
    with pytest.raises(ValueError, match="EUR"):
        one_cell([record("q1", usages=[odd])])


def test_denied_requests_are_not_load() -> None:
    cell = one_cell(
        [
            record(
                "q1",
                tools=3,
                usages=[usage(), usage()],
                events=[
                    event(body_bytes=30_000, truncated=True),
                    event(GatewayOutcome.TIMEOUT, seconds=5),
                    event(GatewayOutcome.DENIED, seconds=0),
                ],
            )
        ]
    )
    [load] = cell.loads
    assert (load.model_requests, load.tool_calls, load.target_requests) == (2, 3, 2)
    assert (load.target_seconds, load.payload_bytes) == (5.5, 30_000)
    assert (cell.denied, cell.unanswered, cell.truncated) == (1, 1, 1)


def test_p95_is_the_nearest_rank() -> None:
    assert spread(range(1, 121)) == Spread(60.5, 114)
    assert spread([3, 1, 2]) == Spread(2, 3)
    assert spread([]) is None


def test_comparisons_pair_questions_and_give_the_later_strategy_first() -> None:
    records = [
        *(record("q1", WRONG, attempt=n) for n in (1, 2, 3)),
        *(record("q1", RIGHT, attempt=n, strategy=B) for n in (1, 2, 3)),
        *(record("q2", RIGHT, attempt=n) for n in (1, 2, 3)),
        *(record("q2", RIGHT if n > 1 else WRONG, attempt=n, strategy=B) for n in (1, 2, 3)),
        *(record("none", ABSTAIN, attempt=n) for n in (1, 2, 3)),
        *(record("none", ABSTAIN, attempt=n, strategy=B) for n in (1, 2, 3)),
    ]
    found = pair(records)
    assert (found.first, found.second) == (A, B)
    assert (found.questions, found.better, found.worse) == (3, 1, 1)
    assert found.interval is not None
    assert found.interval.difference == Fraction(2, 9)
    answerable = pair(records, answerable_only=True)
    assert answerable.questions == 2
    assert answerable.interval is not None
    assert answerable.interval.difference == Fraction(1, 3)


def test_identical_strategies_differ_by_exactly_zero() -> None:
    records = [
        record(case_id, result, attempt=attempt, strategy=strategy)
        for strategy in (A, B)
        for case_id, result in (("q1", RIGHT), ("q2", WRONG), ("none", ABSTAIN))
        for attempt in (1, 2)
    ]
    interval = pair(records).interval
    assert interval is not None
    assert interval.low == interval.difference == interval.high == 0


def test_a_question_with_no_scored_attempt_is_dropped_from_the_pair() -> None:
    records = [
        record("q1", RIGHT),
        record("q2", RIGHT),
        record("none", ABSTAIN),
        record("q1", RIGHT, strategy=B),
        record("q2", WRONG, strategy=B),
        record("none", OUTAGE, strategy=B),
    ]
    found = pair(records)
    assert (found.questions, found.dropped) == (2, 1)
    assert found.interval is not None
    assert found.interval.difference == Fraction(-1, 2)


def test_models_are_never_compared_with_each_other() -> None:
    records = [
        record(q, strategy=s, model=m)
        for q in ("q1", "q2")
        for s in (A, B)
        for m in ("direct", "routed")
    ]
    data = study([Q1, Q2], records)
    assert [(c.model, c.answerable_only) for c in compare(data, build_cells(data))] == [
        ("direct", False),
        ("direct", True),
        ("routed", False),
        ("routed", True),
    ]
