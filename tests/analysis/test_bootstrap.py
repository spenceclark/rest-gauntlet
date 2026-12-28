"""The exact intervals, checked against every possible resample and against known truths."""

import random
from fractions import Fraction
from itertools import product
from math import ceil

import pytest

from rest_gauntlet.analysis.bootstrap import paired_interval


def thirds(*values: int) -> list[Fraction]:
    return [Fraction(value, 3) for value in values]


@pytest.mark.parametrize(
    "differences",
    [
        thirds(3, 1, 0, -1, 0),
        thirds(-3, -2, 3, 3),
        [Fraction(1, 2), Fraction(-1, 3), Fraction(0), Fraction(1), Fraction(1)],
    ],
)
def test_it_matches_listing_every_resample(differences: list[Fraction]) -> None:
    n = len(differences)
    means = sorted(sum(draw, Fraction(0)) / n for draw in product(differences, repeat=n))
    rank = ceil(len(means) * Fraction(25, 1000))
    found = paired_interval(differences)
    assert found is not None
    assert (found.low, found.high) == (means[rank - 1], means[-rank])
    assert found.difference == sum(differences, Fraction(0)) / n


def test_it_agrees_with_random_resampling() -> None:
    rng = random.Random(1)
    differences = [Fraction(rng.randint(-1, 3), 3) for _ in range(40)]
    found = paired_interval(differences)
    assert found is not None
    values = [float(d) for d in differences]
    means = sorted(sum(rng.choices(values, k=40)) / 40 for _ in range(20_000))
    assert float(found.low) == pytest.approx(means[500], abs=0.012)
    assert float(found.high) == pytest.approx(means[-500], abs=0.012)


def test_swapping_the_strategies_mirrors_the_interval() -> None:
    differences = thirds(3, 1, 0, -1, 0, 2)
    one, other = paired_interval(differences), paired_interval([-d for d in differences])
    assert one is not None
    assert other is not None
    assert (one.difference, one.low, one.high) == (-other.difference, -other.high, -other.low)


def test_identical_questions_have_no_width() -> None:
    found = paired_interval(thirds(1) * 40)
    assert found is not None
    assert found.low == found.difference == found.high == Fraction(1, 3)


def test_one_question_has_no_interval() -> None:
    assert paired_interval(thirds(1)) is None
    assert paired_interval([]) is None


def test_repeats_do_not_count_as_extra_questions() -> None:
    """Repeats that always agree add nothing. Treating them as independent narrows wrongly."""
    questions = thirds(3) * 5 + thirds(0) * 15
    nested, independent = paired_interval(questions), paired_interval(questions * 3)
    assert nested is not None
    assert independent is not None
    assert nested.high - nested.low > (independent.high - independent.low) * Fraction(3, 2)
