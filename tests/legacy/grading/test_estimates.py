"""The estimates, against answers worked out by hand."""

import random
from fractions import Fraction
from itertools import product
from math import ceil
from statistics import fmean, pvariance, variance

import pytest

from rest_gauntlet.contracts import AnswerKind, Case, Category, ScalarSpec, Split, StrategyId
from rest_gauntlet.legacy.analysis import estimates
from rest_gauntlet.legacy.analysis.estimates import (
    CLEAN,
    COMBINED,
    CORE,
    DIRTY,
    ENTERPRISE,
    LEGACY,
    SECONDARY,
    Attempt,
    Condition,
    Contrast,
    Measured,
    measure,
)
from rest_gauntlet.legacy.analysis.questions import Question
from rest_gauntlet.legacy.cases import Role
from rest_gauntlet.legacy.profiles import Profile

ALL = (COMBINED, *SECONDARY)
INTERACTION = SECONDARY[-1]


def question(case_id: str, pair: str, group: str = "", stratum: str = "records") -> Question:
    case = Case(
        id=case_id,
        split=Split.DEV,
        category=Category.LOOKUP,
        template_id=case_id,
        question="Made up?",
        answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
    )
    return Question(case, pair, group or pair, stratum, Role.FOCAL)


def scores(
    passes: dict[str, tuple[str, str, str, str]], model: str = "m"
) -> dict[Attempt, bool | None]:
    """For each question, the attempts in each profile: 1 passed, 0 failed, and . has no score."""
    return {
        Attempt(condition, model, case_id, number): None if mark == "." else mark == "1"
        for case_id, cells in passes.items()
        for condition, marks in zip(CORE, cells, strict=True)
        for number, mark in enumerate(marks, 1)
    }


def found(result: Measured | None) -> Measured:
    assert result is not None
    return result


def points(result: Measured, contrast: Contrast) -> Fraction:
    return result.find(contrast).difference * 100


def test_the_specs_worked_example() -> None:
    """Clean 96%, Legacy 90%, Dirty 88% and Enterprise 76%."""
    marks = [
        tuple("1" if i < passes else "0" for passes in (48, 45, 44, 38))  # Of 50.
        for i in range(50)
    ]
    names = [f"q{i}" for i in range(50)]
    questions = [question(name, name) for name in names]
    cells = {name: (m[0], m[1], m[2], m[3]) for name, m in zip(names, marks, strict=True)}
    result = found(measure(scores(cells), questions, ALL, ["m"]))
    assert [result.rates[c] * 100 for c in CORE] == [96, 90, 88, 76]
    assert [points(result, c) for c in ALL] == [-20, -6, -8, -12, -14, -6]


def test_identical_cells_give_exactly_zero() -> None:
    rng = random.Random(1)
    names = [f"q{i}" for i in range(12)]
    questions = [question(n, f"p{i // 2}", f"g{i // 4}", f"s{i // 8}") for i, n in enumerate(names)]
    cells = {n: ("".join(rng.choice("01") for _ in range(3)),) * 4 for n in names}
    result = found(measure(scores(cells), questions, ALL, ["m"]))
    for estimate in result.estimates:
        assert estimate.difference == 0
        assert estimate.interval == (0.0, 0.0)
        assert estimate.without_one_group == (Fraction(0), Fraction(0))
        assert estimate.bounds == (Fraction(0), Fraction(0))


def test_attempts_then_questions_then_scenarios_are_averaged() -> None:
    """An unbalanced set, where another order would give another answer.

    Clean to Enterprise: `a` has one complete attempt of two and falls by 1, `b` falls by 1/2, so
    their scenario falls by 3/4. `c` and `d` do not change. The mean is -3/8, not the -2/7 of
    counting attempts alike.
    """
    questions = [question("a", "p"), question("b", "p"), question("c", "q"), question("d", "q")]
    cells = {
        "a": ("11", "11", "11", "0."),
        "b": ("11", "11", "11", "01"),
        "c": ("11", "11", "11", "11"),
        "d": ("00", "00", "00", "00"),
    }
    result = found(measure(scores(cells), questions, ALL, ["m"]))
    assert result.find(COMBINED).difference == Fraction(-3, 8)
    assert (result.blocks, result.incomplete_blocks) == (7, 1)
    # With both attempts at `a`, the scenario falls by 1/2 or 3/4, depending on the missing one.
    assert result.find(COMBINED).bounds == (Fraction(-3, 8), Fraction(-1, 4))


def test_models_count_equally_whatever_their_number_of_attempts() -> None:
    first = scores({"a": ("1", "1", "1", "0")}, "one")
    second = scores({"a": ("111", "111", "111", "111")}, "two")
    result = found(measure(first | second, [question("a", "p")], ALL, ["one", "two"]))
    assert result.find(COMBINED).difference == Fraction(-1, 2)


def test_a_scenario_without_a_complete_block_is_left_out_whole() -> None:
    questions = [question("a", "p"), question("b", "p"), question("c", "q")]
    cells = {
        "a": ("1", "1", ".", "1"),
        "b": ("1", "1", "1", "0"),
        "c": ("1", "1", "1", "1"),
    }
    result = found(measure(scores(cells), questions, ALL, ["m"]))
    assert result.left_out == ("p",)
    assert (result.scenarios, result.questions) == (1, 1)
    assert points(result, COMBINED) == 0
    # Dirty is no part of this difference, so its missing attempt does not widen the bounds.
    assert result.find(COMBINED).bounds == (Fraction(-1, 4), Fraction(-1, 4))
    interaction = result.find(INTERACTION).bounds
    assert interaction[1] - interaction[0] == Fraction(1, 4)
    assert measure(scores(cells), questions[:2], ALL, ["m"]) is None


def test_an_attempt_that_one_profile_never_scheduled_is_incomplete() -> None:
    given = scores({"a": ("11", "11", "11", "1")})
    result = found(measure(given, [question("a", "p")], ALL, ["m"]))
    assert (result.blocks, result.incomplete_blocks) == (1, 1)


def test_the_interval_matches_listing_every_redraw(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two strata, one with a group of two scenarios. Exact against the random draws."""
    questions = [
        question("a", "a", "g1", "s"),
        question("b", "b", "g1", "s"),
        question("c", "c", "g2", "s"),
        question("d", "d", "g3", "t"),
        question("e", "e", "g4", "t"),
    ]
    falls = {"a": 1, "b": 1, "c": 0, "d": 1, "e": 0}
    cells = {n: ("1", "1", "1", "0" if fall else "1") for n, fall in falls.items()}
    monkeypatch.setattr(estimates, "REDRAWS", 40_000)
    estimates._draws.cache_clear()
    interval = found(measure(scores(cells), questions, ALL, ["m"])).find(COMBINED).interval
    estimates._draws.cache_clear()
    # With two groups in each stratum, a redraw takes one. The first has two scenarios that fall.
    every = sorted(-3 / 5 * i - 2 / 5 * k for i, k in product((1, 0), (1, 0)))
    rank = ceil(len(every) * 0.025)
    assert interval == pytest.approx((every[rank - 1], every[-rank]))


def test_the_interval_matches_exact_percentiles_inside_the_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Groups of 1, 2, 1 and 3 scenarios in one stratum, and of 1, 1 and 2 in the other."""
    groups = {"s": ((1,), (1, 0), (0,), (0, 0, 1)), "t": ((1,), (0,), (0, 0))}
    questions, cells = [], {}
    for stratum, members in groups.items():
        for g, falls in enumerate(members):
            for i, fall in enumerate(falls):
                name = f"{stratum}{g}{i}"
                questions.append(question(name, name, f"{stratum}{g}", stratum))
                cells[name] = ("1", "1", "1", "0" if fall else "1")
    monkeypatch.setattr(estimates, "REDRAWS", 40_000)
    estimates._draws.cache_clear()
    interval = found(measure(scores(cells), questions, ALL, ["m"])).find(COMBINED).interval
    estimates._draws.cache_clear()

    def mean_fall(drawn: tuple[tuple[int, ...], ...]) -> Fraction:
        pooled = [fall for group in drawn for fall in group]
        return Fraction(sum(pooled), len(pooled))

    # Three of four groups, and two of three, each in every order.
    every = sorted(
        -Fraction(7, 11) * mean_fall(s) - Fraction(4, 11) * mean_fall(t)
        for s in product(groups["s"], repeat=3)
        for t in product(groups["t"], repeat=2)
    )
    rank = ceil(len(every) * 0.025)
    low, high = every[rank - 1], every[-rank]
    assert every[0] < low < high < every[-1]
    assert interval == pytest.approx((float(low), float(high)))


def test_the_redraws_have_the_spread_of_a_mean() -> None:
    """Their variance is that of a stratified mean, which the usual bootstrap understates."""
    rng = random.Random(3)
    names = [f"q{i}" for i in range(24)]
    questions = [question(n, n, stratum=f"s{i % 3}") for i, n in enumerate(names)]
    cells = {n: ("1", "1", "1", rng.choice("01")) for n in names}
    strata = [[float(cells[n][3]) for n in names[i::3]] for i in range(3)]
    expected = sum(variance(values) / 8 for values in strata) / 9
    draws = estimates._draws((8, 8, 8))
    redrawn = [
        sum(fmean(values[i] for i in drawn[n]) for values, drawn in zip(strata, draws, strict=True))
        / 3
        for n in range(estimates.REDRAWS)
    ]
    assert pvariance(redrawn) == pytest.approx(expected, rel=0.05)
    assert found(measure(scores(cells), questions, ALL, ["m"])).groups == 24


def test_the_stratum_of_a_lone_group_is_named() -> None:
    questions = [question("a", "a", stratum="s"), question("b", "b"), question("c", "c")]
    cells = {"a": ("1", "1", "1", "0"), "b": ("1", "1", "1", "0"), "c": ("1", "1", "1", "1")}
    result = found(measure(scores(cells), questions, ALL, ["m"]))
    assert result.lone_strata == ("s",)
    assert result.find(COMBINED).interval is not None
    alone = found(measure(scores(cells), questions[:1], ALL, ["m"])).find(COMBINED)
    assert alone.interval is None
    assert alone.without_one_group is None


def test_leaving_out_a_group_leaves_out_all_its_scenarios() -> None:
    questions = [question("a", "a", "g1"), question("b", "b", "g1"), question("c", "c", "g2")]
    cells = {"a": ("1", "1", "1", "0"), "b": ("1", "1", "1", "0"), "c": ("1", "1", "1", "1")}
    result = found(measure(scores(cells), questions, ALL, ["m"]))
    assert result.find(COMBINED).without_one_group == (Fraction(-1), Fraction(0))


def test_conditions_can_be_strategies_in_one_profile() -> None:
    b, c = (Condition(Profile.ENTERPRISE, s) for s in (StrategyId.B, StrategyId.C))
    given: dict[Attempt, bool | None] = {
        Attempt(b, "m", "a", 1): False,
        Attempt(c, "m", "a", 1): True,
    }
    contrast = Contrast("C - B", {c: 1, b: -1})
    result = found(measure(given, [question("a", "p")], [contrast], ["m"], [b, c]))
    assert result.find(contrast).difference == 1


def test_the_contrasts_are_the_specs() -> None:
    assert COMBINED.weights == {ENTERPRISE: 1, CLEAN: -1}
    assert [c.weights for c in SECONDARY] == [
        {LEGACY: 1, CLEAN: -1},
        {DIRTY: 1, CLEAN: -1},
        {ENTERPRISE: 1, DIRTY: -1},
        {ENTERPRISE: 1, LEGACY: -1},
        {ENTERPRISE: 1, DIRTY: -1, LEGACY: -1, CLEAN: 1},
    ]
