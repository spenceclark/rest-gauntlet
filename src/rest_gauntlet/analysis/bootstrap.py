"""Paired question-level bootstrap intervals.

Pass rates are computed exactly instead of by random draws, as explained here. Ratios are drawn.

A resample draws whole questions with replacement. Each question brings one number: the pass
rate of one strategy over its repeats, minus that of the other. Repeats therefore stay nested
in their question, and both strategies always see the same questions.

The resampled total is a sum of n independent draws, so its full distribution is an n-fold
convolution. That is what random resampling approximates, so there is no seed and no noise.
"""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from math import ceil, lcm

LEVEL = Fraction(95, 100)
REDRAWS = 100_000
SEED = 20261228


@dataclass(frozen=True)
class Interval:
    difference: Fraction
    low: Fraction
    high: Fraction


def paired_interval(differences: Sequence[Fraction], level: Fraction = LEVEL) -> Interval | None:
    """The mean difference with its percentile interval. None for fewer than two questions."""
    if len(differences) < 2:
        return None
    return _interval(tuple(sorted(differences)), level)


@cache
def _interval(differences: tuple[Fraction, ...], level: Fraction) -> Interval:
    n = len(differences)
    scale = lcm(*(d.denominator for d in differences))
    lowest = differences[0]
    # Whole steps above the smallest difference, so a total can index a list.
    steps = [int((d - lowest) * scale) for d in differences]
    ways = [1]
    for _ in range(n):
        ways = _add_draw(ways, steps)

    def mean(total_steps: int) -> Fraction:
        return lowest + Fraction(total_steps, scale * n)

    tail = (1 - level) / 2 * n**n
    top = len(ways) - 1
    return Interval(
        difference=sum(differences, Fraction(0)) / n,
        low=mean(_first_reaching(ways, tail)),
        high=mean(top - _first_reaching(ways[::-1], tail)),
    )


def _add_draw(ways: list[int], steps: Sequence[int]) -> list[int]:
    """How many equally likely ways give each total after one more draw."""
    result = [0] * (len(ways) + max(steps))
    for step in set(steps):
        count = steps.count(step)
        for total, number in enumerate(ways):
            result[total + step] += count * number
    return result


def _first_reaching(ways: Sequence[int], tail: Fraction) -> int:
    seen = 0
    for total, number in enumerate(ways):
        seen += number
        if seen >= tail:
            return total
    raise AssertionError("the tail is less than the whole distribution")


def drawn_estimates[T](
    questions: Sequence[T], measure: Callable[[Sequence[T]], float], redraws: int = REDRAWS
) -> list[float]:
    """The measure on random resamples, sorted. For ratios, whose sums have no common step.

    The seed is fixed, so every comparison of the same questions redraws the same ones.
    """
    rng = random.Random(SEED)
    return sorted(measure(rng.choices(questions, k=len(questions))) for _ in range(redraws))


def percentile_limits(estimates: Sequence[float], level: Fraction = LEVEL) -> tuple[float, float]:
    """The limits that leave the same share of sorted estimates out at each end."""
    outside = ceil((1 - level) / 2 * len(estimates))
    return estimates[outside - 1], estimates[-outside]
