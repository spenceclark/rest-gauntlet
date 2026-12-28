"""The rules of docs/analysis-plan.md, on runs with known results."""

from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction
from math import exp, log
from pathlib import Path

import pytest

from rest_gauntlet.analysis.planned import (
    ACCURACY_MARGIN,
    RATIO_MARGIN,
    Effect,
    Label,
    Outcome,
    Planned,
    PlannedAnalysis,
    analyse,
    wording,
)
from rest_gauntlet.analysis.report import write_report
from rest_gauntlet.contracts import RunKey, RunOutcome, RunRecord, StrategyId

from .synthetic import LIMITS, WRONG, case, event, failed_usage, record, study, usage

A, B, C = StrategyId.A, StrategyId.B, StrategyId.C
CASES = [case(f"q{n}") for n in range(1, 5)]
IDS = [c.id for c in CASES]
BOTH = ("direct", "routed")
NOT_RULED_OUT = "30% cheaper. A meaningful loss of accuracy was not ruled out"


def run_analysis(
    records: Sequence[RunRecord], unrecorded: Sequence[RunKey] = ()
) -> PlannedAnalysis:
    found = analyse(study(CASES, records, unrecorded=unrecorded))
    assert found is not None
    return found


def effect(estimate: float, wide: tuple[float, float], narrow: tuple[float, float]) -> Effect:
    """Decimal points as written, so that 0.05 is exactly the margin."""
    return Effect(*(Fraction(str(value)) for value in (estimate, *wide, *narrow)))


def result(found: PlannedAnalysis, outcome: Outcome, strategy: StrategyId = A) -> Planned:
    planned = found.find(outcome, strategy)
    assert planned is not None
    return planned


def ratio(planned: Planned) -> float:
    assert planned.effect is not None
    return exp(planned.effect.estimate)


@pytest.mark.parametrize(
    ("wide", "narrow", "estimate", "label"),
    [
        ((0.01, 0.12), (0.02, 0.10), 0.05, Label.MEANINGFUL),
        ((0.01, 0.06), (0.02, 0.05), 0.03, Label.SMALL),
        ((-0.06, 0.06), (-0.05, 0.05), 0.0, Label.TIE),
        ((-0.06, 0.07), (-0.05, 0.06), 0.0, Label.INCONCLUSIVE),
        # Touching zero is not leaving it out.
        ((0.0, 0.2), (0.02, 0.18), 0.1, Label.INCONCLUSIVE),
        ((-0.2, -0.01), (-0.18, -0.02), -0.1, Label.MEANINGFUL),
    ],
)
def test_labels(
    wide: tuple[float, float], narrow: tuple[float, float], estimate: float, label: Label
) -> None:
    assert effect(estimate, wide, narrow).label(ACCURACY_MARGIN) is label


def test_ratio_margins_are_a_fifth_cheaper_or_a_quarter_dearer() -> None:
    assert float(RATIO_MARGIN) == log(1.25) == pytest.approx(-log(0.8))


@pytest.mark.parametrize(
    ("wide", "narrow", "expected"),
    [
        ((-0.04, 0.04), (-0.03, 0.03), "30% cheaper, with no meaningful loss of accuracy"),
        ((-0.04, -0.01), (-0.03, -0.02), "30% cheaper, with a small loss of accuracy"),
        ((-0.12, -0.01), (-0.10, -0.02), "30% cheaper, but less accurate"),
        (
            (-0.12, 0.02),
            (-0.10, 0.01),
            NOT_RULED_OUT,
        ),
        # A lower end of exactly five points is not above it.
        (
            (-0.06, 0.02),
            (-0.05, 0.01),
            NOT_RULED_OUT,
        ),
    ],
)
def test_wording(wide: tuple[float, float], narrow: tuple[float, float], expected: str) -> None:
    saving = Planned(
        Outcome.COST, A, ("m",), 40, 0, effect(log(0.7), (log(0.6), log(0.8)), (log(0.6), log(0.8)))
    )
    accuracy = Planned(Outcome.ACCURACY, A, ("m",), 40, 0, effect(sum(narrow) / 2, wide, narrow))
    assert wording(saving, accuracy) == expected


def test_only_a_shown_saving_gets_a_sentence() -> None:
    dearer = effect(0.3, (0.1, 0.5), (0.2, 0.4))
    unclear = effect(-0.3, (-0.6, 0.1), (-0.5, 0.0))
    for found in (dearer, unclear, None):
        assert wording(Planned(Outcome.TIME, A, ("m",), 40, 0, found), None) is None


def test_attempts_are_averaged_before_questions_are_compared() -> None:
    """One strategy lost an attempt. Totals would make it look a third faster."""
    records = [
        record(q, strategy=s, attempt=n, seconds=30)
        for q in IDS
        for s in (A, B)
        for n in (1, 2, 3)
        if not (q == "q1" and s is A and n == 3)
    ]
    records.append(record("q1", RunOutcome.INFRASTRUCTURE_ERROR, attempt=3))
    found = run_analysis(records)
    assert ratio(result(found, Outcome.TIME)) == pytest.approx(1)
    assert result(found, Outcome.TIME).label is None  # Uniform, so there is no interval.


def test_a_typical_ratio_does_not_follow_the_biggest_question() -> None:
    records = [record(q, strategy=B, seconds=1000 if q == "q1" else 10) for q in IDS]
    records += [record(q, seconds=1000 if q == "q1" else 5) for q in IDS]
    assert ratio(result(run_analysis(records), Outcome.TIME)) == pytest.approx(0.5**0.75)


def test_models_count_equally() -> None:
    records = [record(q, strategy=B, model=m) for q in IDS for m in BOTH]
    records += [record(q, WRONG) for q in IDS] + [record(q, model="routed") for q in IDS]
    accuracy = result(run_analysis(records), Outcome.ACCURACY)
    assert accuracy.effect is not None
    assert accuracy.effect.estimate == Fraction(-1, 2)
    assert accuracy.models == ("direct", "routed")


def test_a_model_that_cannot_run_a_strategy_is_left_out_of_that_comparison_only() -> None:
    records = [
        record(q, strategy=s, model=m) for q in IDS for s in (B, C) for m in ("direct", "routed")
    ]
    records += [record(q) for q in IDS]
    found = run_analysis(records)
    assert result(found, Outcome.COST).models == ("direct",)
    assert result(found, Outcome.COST).left_out == 0
    assert result(found, Outcome.COST, C).models == ("direct", "routed")


REFUSED = [failed_usage("HTTP 400: too many tools")]


def test_a_strategy_the_provider_always_refuses_is_unsupported_and_not_a_fast_failure() -> None:
    records = [record(q, strategy=s, model=m) for q in IDS for s in (A, B) for m in BOTH]
    refused = [
        record(r.key.case_id, RunOutcome.MODEL_ERROR, model="routed", usages=REFUSED, seconds=0.1)
        if (r.key.model, r.key.strategy) == ("routed", A)
        else r
        for r in records
    ]
    found = run_analysis(refused)
    assert found.unsupported == (("routed", A),)
    for outcome in Outcome:
        assert result(found, outcome).models == ("direct",)
        assert result(found, outcome).left_out == 0
        assert ratio(result(found, outcome)) == 1
    assert found.overview[0].pass_rate == 1
    assert found.missing_as_failures == ()

    # One answered run shows that the model can run it, so the refusals are failures.
    answered = [r for r in records if r.key.case_id == "q1"]
    found = run_analysis(answered + [r for r in refused if r.key.case_id != "q1"])
    assert found.unsupported == ()
    accuracy = result(found, Outcome.ACCURACY).effect
    assert accuracy is not None
    assert accuracy.estimate == Fraction(-3, 8)


def test_missing_attempts_are_repeated_as_failures() -> None:
    records = [record(q, strategy=s) for q in IDS for s in (A, B)]
    assert run_analysis(records).missing_as_failures == ()
    records[0] = record("q1", RunOutcome.INFRASTRUCTURE_ERROR)
    found = run_analysis(records)
    main = result(found, Outcome.ACCURACY)
    assert (main.questions, main.left_out) == (3, 1)
    [check] = found.missing_as_failures
    assert check.questions == 4
    assert check.effect is not None
    assert check.effect.estimate == Fraction(-1, 4)


def test_an_unfinished_round_is_left_out_for_every_strategy() -> None:
    records = [record(q, strategy=s, attempt=1) for q in IDS for s in (A, B)]
    records += [record("q1", WRONG, attempt=2)]
    found = run_analysis(records, [record("q1", strategy=B, attempt=2).key])
    assert (found.rounds, found.unfinished) == ((1,), (2,))
    accuracy = result(found, Outcome.ACCURACY)
    assert accuracy.effect is not None
    assert accuracy.effect.estimate == 0


def test_a_run_of_unknown_cost_is_left_out_of_the_cost_ratio_only() -> None:
    lost = [failed_usage("ReadError: gone"), usage()]
    records = [record(q, strategy=B) for q in IDS]
    records += [record(q, usages=lost if q == "q1" else None, seconds=20) for q in IDS]
    found = run_analysis(records)
    assert (result(found, Outcome.COST).questions, result(found, Outcome.COST).left_out) == (3, 1)
    assert result(found, Outcome.TIME).questions == 4
    [check] = found.without_retries
    assert check.questions == 3
    assert not found.overview[0].spend.complete
    assert found.overview[0].spend.known == Decimal("0.012")


def test_load_is_a_ratio_of_totals() -> None:
    records = [record(q, strategy=B, events=[event()] * 2) for q in IDS]
    records += [record(q, events=[event()] * (5 if q == "q1" else 1)) for q in IDS]
    [load] = run_analysis(records).requests
    assert load.ratio == pytest.approx(1)


def test_nothing_to_compare_without_the_reference() -> None:
    assert analyse(study(CASES, [record(q, strategy=s) for q in IDS for s in (A, C)])) is None


def test_a_disagreeing_total_is_put_beside_the_saving(tmp_path: Path) -> None:
    """Cheaper on every question but one, which costs so much that the total is higher."""
    dear = [usage(output_tokens=10_000)]
    cheap = [usage(output_tokens=1, cache_read_tokens=0, uncached_input_tokens=100)]
    many = [case(f"n{i}") for i in range(12)]
    records = [record(c.id, strategy=B) for c in many]
    records += [
        record(
            c.id,
            usages=dear if c.id == "n0" else cheap,
        )
        for c in many
    ]
    write_report(study(many, records), LIMITS, tmp_path)
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "cheaper, with no meaningful loss of accuracy. But its total spend was higher" in report
    assert "nothing in this report is confirmatory" in report
