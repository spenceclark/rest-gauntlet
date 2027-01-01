"""The five differences between profiles and the interaction, with paired intervals.

The rules are in docs/legacy-analysis-plan.md. Changing anything here changes that plan.

Attempts are averaged within a question, then the two questions within a scenario, then models,
then scenarios. A block is one attempt at one question by one model, in every condition compared.
Only complete blocks count, so each side of a difference always has the same questions, attempts
and models.
"""

import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from itertools import groupby
from typing import NamedTuple

from rest_gauntlet.analysis.bootstrap import percentile_limits
from rest_gauntlet.contracts import StrategyId

from ..profiles import Profile
from .questions import Question

REDRAWS = 10_000
SEED = 20270101


class Condition(NamedTuple):
    profile: Profile
    strategy: StrategyId = StrategyId.E

    def __str__(self) -> str:
        return f"{self.profile}/{self.strategy}"


class Attempt(NamedTuple):
    condition: Condition
    model: str
    case_id: str
    number: int


type Scores = Mapping[Attempt, bool | None]
"""Every scheduled attempt. None has no score: it is missing, or still an outage."""


@dataclass(frozen=True)
class Contrast:
    name: str
    weights: Mapping[Condition, int]


CLEAN, LEGACY, DIRTY, ENTERPRISE = (Condition(profile) for profile in Profile)
CORE = (CLEAN, LEGACY, DIRTY, ENTERPRISE)
COMBINED = Contrast("Both changes (Enterprise − Clean)", {ENTERPRISE: 1, CLEAN: -1})  # noqa: RUF001
SECONDARY = (
    Contrast(
        "Interface, original records (Legacy − Clean)",  # noqa: RUF001
        {LEGACY: 1, CLEAN: -1},
    ),
    Contrast(
        "Records, original interface (Dirty − Clean)",  # noqa: RUF001
        {DIRTY: 1, CLEAN: -1},
    ),
    Contrast(
        "Interface, modified records (Enterprise − Dirty)",  # noqa: RUF001
        {ENTERPRISE: 1, DIRTY: -1},
    ),
    Contrast(
        "Records, legacy interface (Enterprise − Legacy)",  # noqa: RUF001
        {ENTERPRISE: 1, LEGACY: -1},
    ),
    Contrast(
        "Interaction",
        {ENTERPRISE: 1, DIRTY: -1, LEGACY: -1, CLEAN: 1},
    ),
)


@dataclass(frozen=True)
class Estimate:
    contrast: Contrast
    difference: Fraction
    interval: tuple[float, float] | None
    """95%. None if every stratum has only one group, since nothing can then be redrawn."""
    without_one_group: tuple[Fraction, Fraction] | None
    """The lowest and highest difference with one group left out."""
    bounds: tuple[Fraction, Fraction]
    """With each attempt that has no score counted as badly, and then as well, as possible. Uses
    every scheduled attempt, so it equals `difference` if all have a score."""


@dataclass(frozen=True)
class Measured:
    conditions: tuple[Condition, ...]
    models: tuple[str, ...]
    rates: Mapping[Condition, Fraction]
    """Averaged as the estimates are, over the same blocks."""
    estimates: tuple[Estimate, ...]
    scenarios: int
    questions: int
    groups: int
    left_out: tuple[str, ...]
    """Scenarios with a question that has no complete block for some model."""
    blocks: int
    incomplete_blocks: int
    lone_strata: tuple[str, ...]
    """With one group, these add no uncertainty to the interval, which is then too narrow."""

    def find(self, contrast: Contrast) -> Estimate:
        return next(e for e in self.estimates if e.contrast is contrast)


@dataclass(frozen=True)
class _Scenario:
    pair_id: str
    stratum: str
    group_id: str
    values: Mapping[Condition, Fraction]


def measure(
    scores: Scores,
    questions: Iterable[Question],
    contrasts: Sequence[Contrast],
    models: Sequence[str],
    conditions: Sequence[Condition] = CORE,
) -> Measured | None:
    """None if no scenario is complete. A scenario is the part of its pair in `questions`."""
    pairs: dict[str, list[Question]] = defaultdict(list)
    for question in questions:
        pairs[question.pair_id].append(question)
    numbers: dict[tuple[str, str], set[int]] = defaultdict(set)
    for attempt in scores:
        if attempt.condition in conditions:
            numbers[attempt.model, attempt.case_id].add(attempt.number)

    def score(condition: Condition, model: str, case_id: str, number: int) -> bool | None:
        return scores.get(Attempt(condition, model, case_id, number))

    complete: dict[tuple[str, str], list[int]] = {}
    for model in models:
        for members in pairs.values():
            for question in members:
                where = model, question.case.id
                complete[where] = [
                    n
                    for n in numbers[where]
                    if None not in {score(c, *where, n) for c in conditions}
                ]
    scenarios, left_out = [], []
    for pair_id, members in sorted(pairs.items()):
        if not all(complete[model, q.case.id] for model in models for q in members):
            left_out.append(pair_id)
            continue
        values = {
            c: _mean(
                _mean(
                    _mean(
                        Fraction(bool(score(c, model, q.case.id, n)))
                        for n in complete[model, q.case.id]
                    )
                    for q in members
                )
                for model in models
            )
            for c in conditions
        }
        scenarios.append(_Scenario(pair_id, members[0].stratum, members[0].group_id, values))
    if not scenarios:
        return None

    def filled(contrast: Contrast, best: bool) -> Fraction:
        """The difference over every scheduled attempt, with the unscored ones filled in."""

        def value(c: Condition, model: str, case_id: str, number: int) -> Fraction:
            found = score(c, model, case_id, number)
            return Fraction((contrast.weights[c] > 0) == best if found is None else found)

        return _mean(
            sum(
                (
                    weight
                    * _mean(
                        _mean(
                            _mean(
                                value(c, model, q.case.id, n)
                                # Nothing was scheduled at all: one unknown attempt.
                                for n in numbers[model, q.case.id] or {1}
                            )
                            for q in members
                        )
                        for model in models
                    )
                    for c, weight in contrast.weights.items()
                ),
                Fraction(0),
            )
            for members in pairs.values()
        )

    strata = _strata(scenarios)
    used = {s.pair_id for s in scenarios}
    blocks = sum(len(found) for found in complete.values())
    return Measured(
        conditions=tuple(conditions),
        models=tuple(models),
        rates={c: _mean(s.values[c] for s in scenarios) for c in conditions},
        estimates=tuple(
            Estimate(
                contrast=contrast,
                difference=_mean(_effect(s, contrast) for s in scenarios),
                interval=_interval(scenarios, contrast),
                without_one_group=_without_one_group(scenarios, contrast),
                bounds=(filled(contrast, False), filled(contrast, True)),
            )
            for contrast in contrasts
        ),
        scenarios=len(scenarios),
        questions=sum(len(members) for pair_id, members in pairs.items() if pair_id in used),
        groups=sum(len(groups) for groups in strata.values()),
        left_out=tuple(left_out),
        blocks=blocks,
        incomplete_blocks=sum(len(numbers[where]) for where in complete) - blocks,
        lone_strata=tuple(name for name, groups in strata.items() if len(groups) == 1),
    )


def _mean(values: Iterable[Fraction]) -> Fraction:
    listed = list(values)
    return sum(listed, Fraction(0)) / len(listed)


def _effect(scenario: _Scenario, contrast: Contrast) -> Fraction:
    return sum((w * scenario.values[c] for c, w in contrast.weights.items()), Fraction(0))


def _strata(scenarios: Iterable[_Scenario]) -> dict[str, list[list[_Scenario]]]:
    """The groups in each stratum, in a fixed order."""
    ordered = sorted(scenarios, key=lambda s: (s.stratum, s.group_id, s.pair_id))
    return {
        stratum: [list(group) for _, group in groupby(members, key=lambda s: s.group_id)]
        for stratum, members in groupby(ordered, key=lambda s: s.stratum)
    }


def _without_one_group(
    scenarios: Sequence[_Scenario], contrast: Contrast
) -> tuple[Fraction, Fraction] | None:
    groups = {s.group_id for s in scenarios}
    if len(groups) < 2:
        return None
    found = [
        _mean(_effect(s, contrast) for s in scenarios if s.group_id != group) for group in groups
    ]
    return min(found), max(found)


def _interval(scenarios: Sequence[_Scenario], contrast: Contrast) -> tuple[float, float] | None:
    """Redraws whole groups within each stratum, whose share of the scenarios stays fixed."""
    strata = _strata(scenarios)
    if all(len(groups) == 1 for groups in strata.values()):
        return None
    estimates = [0.0] * REDRAWS
    # The same draws for every contrast, model and part of the questions with these strata.
    layout = tuple(len(groups) for groups in strata.values())
    for groups, drawn in zip(strata.values(), _draws(layout), strict=True):
        sizes = [len(group) for group in groups]
        sums = [float(sum((_effect(s, contrast) for s in group), Fraction(0))) for group in groups]
        share = sum(sizes) / len(scenarios)
        for i, draw in enumerate(drawn):
            total = sum(map(sums.__getitem__, draw))
            estimates[i] += share * total / sum(map(sizes.__getitem__, draw))
    return percentile_limits(sorted(estimates))


@cache
def _draws(layout: tuple[int, ...]) -> list[list[list[int]]]:
    """For each stratum, which groups each redraw takes.

    It takes one fewer than there are. With as many, the spread of the redraws is too small by a
    factor of (n - 1) / n, which matters with only eight groups in a stratum.
    """
    rng = random.Random(SEED)
    return [[rng.choices(range(n), k=max(n - 1, 1)) for _ in range(REDRAWS)] for n in layout]
