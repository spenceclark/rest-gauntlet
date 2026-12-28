"""The comparisons fixed in docs/analysis-plan.md before the scored run.

Changing anything here changes the plan, so record it in the plan's last section too.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from math import exp, log
from statistics import fmean

from rest_gauntlet.contracts import StrategyId
from rest_gauntlet.runner import uncached_equivalent

from .bootstrap import LEVEL, drawn_estimates, paired_interval, percentile_limits
from .data import Run, Study
from .measures import (
    Load,
    Spread,
    Total,
    rejected,
    retried_errors,
    spend,
    spread,
    total_cost,
)

REFERENCE = StrategyId.B
DIFFERENCE_LEVEL = Fraction(99, 100)
ACCURACY_MARGIN = Fraction(5, 100)
RATIO_MARGIN = Fraction(log(1.25))
"""On the log scale, so 0.80 and 1.25 are equally far from no difference."""

type Pair = tuple[str, StrategyId]
type Values = Mapping[Pair, Mapping[str, Fraction]]
"""For each model and strategy, the mean over the scored attempts at each question."""


class Outcome(StrEnum):
    ACCURACY = "accuracy"
    COST = "cost"
    TIME = "time"


class Label(StrEnum):
    MEANINGFUL = "Meaningful difference"
    SMALL = "Small difference"
    TIE = "Tie"
    INCONCLUSIVE = "Inconclusive"


@dataclass(frozen=True)
class Effect:
    """Against no difference at zero: a difference in pass rate, or the log of a ratio."""

    estimate: Fraction
    low_99: Fraction
    high_99: Fraction
    low_95: Fraction
    high_95: Fraction

    @property
    def uniform(self) -> bool:
        """Every question gave the same difference, so resampling cannot show the uncertainty."""
        return self.low_99 == self.high_99

    @property
    def differs(self) -> bool:
        return self.low_99 > 0 or self.high_99 < 0

    def label(self, margin: Fraction) -> Label:
        if self.differs:
            return Label.MEANINGFUL if abs(self.estimate) >= margin else Label.SMALL
        if abs(self.low_95) <= margin and abs(self.high_95) <= margin:
            return Label.TIE
        return Label.INCONCLUSIVE


@dataclass(frozen=True)
class Planned:
    """One strategy against the reference, averaged over models and then questions."""

    outcome: Outcome
    strategy: StrategyId
    models: tuple[str, ...]
    """Models with at least one question in the comparison."""
    questions: int
    left_out: int
    """Pairs of question and model without a usable value on both sides."""
    effect: Effect | None

    @property
    def label(self) -> Label | None:
        margin = ACCURACY_MARGIN if self.outcome is Outcome.ACCURACY else RATIO_MARGIN
        return self.effect.label(margin) if self.effect and not self.effect.uniform else None


@dataclass(frozen=True)
class Overview:
    """What one strategy did over every model."""

    strategy: StrategyId
    models: int
    pass_rate: float | None
    """The mean of the models' pass rates."""
    spend: Total[Decimal]
    spend_ratio: float | None
    """Total spend against the reference, for each model and then their geometric mean."""
    seconds: Spread | None
    requests: float | None
    """Mean requests to InvenTree in a run."""


@dataclass(frozen=True)
class RequestRatio:
    strategy: StrategyId
    ratio: float
    low_95: float | None
    high_95: float | None


@dataclass(frozen=True)
class PlannedAnalysis:
    rounds: tuple[int, ...]
    """Attempts that every question, strategy and model had. Only these are analysed."""
    unfinished: tuple[int, ...]
    unsupported: tuple[Pair, ...]
    """Left out on both sides, because the model could not run the strategy at all."""
    overview: tuple[Overview, ...]
    main: tuple[Planned, ...]
    missing_as_failures: tuple[Planned, ...]
    """Empty when no attempt is missing."""
    without_retries: tuple[Planned, ...]
    uncached: tuple[Planned, ...]
    requests: tuple[RequestRatio, ...]

    def find(self, outcome: Outcome, strategy: StrategyId) -> Planned | None:
        return next((p for p in self.main if p.outcome is outcome and p.strategy is strategy), None)


def analyse(study: Study) -> PlannedAnalysis | None:
    """None if the reference strategy, or anything to compare with it, was not scheduled."""
    others = [strategy for strategy in study.strategies if strategy is not REFERENCE]
    if REFERENCE not in study.strategies or not others:
        return None
    rounds, unfinished = _rounds(study)
    unsupported = _unsupported(study)
    pairs = {(key.model, key.strategy) for key in study.schedule} - unsupported
    runs = [
        run
        for run in study.runs
        if run.record.key.attempt in rounds
        and (run.record.key.model, run.record.key.strategy) in pairs
    ]
    scored = [run for run in runs if run.scored]

    def cost(run: Run) -> Fraction | None:
        return _known(total_cost(run.record.usage, study.prices[run.record.key.model], spend))

    def uncached(run: Run) -> Fraction | None:
        price = study.prices[run.record.key.model]
        return _known(total_cost(run.record.usage, price, uncached_equivalent))

    accuracy = _means(scored, lambda run: Fraction(run.grade.passed))
    planned = [(Outcome.ACCURACY, accuracy), (Outcome.COST, _means(scored, cost))]
    planned.append((Outcome.TIME, _means(scored, _seconds)))
    steady = [run for run in scored if not retried_errors(run.record)]

    def compare(outcome: Outcome, values: Values) -> tuple[Planned, ...]:
        return tuple(_planned(study, pairs, outcome, values, strategy) for strategy in others)

    counted = Counted.of(study, pairs, rounds, runs)
    return PlannedAnalysis(
        rounds=rounds,
        unfinished=unfinished,
        unsupported=tuple(sorted(unsupported)),
        overview=tuple(_overview(study, pairs, runs, strategy) for strategy in study.strategies),
        main=tuple(p for outcome, values in planned for p in compare(outcome, values)),
        missing_as_failures=compare(Outcome.ACCURACY, counted.rates) if counted.missing else (),
        without_retries=compare(Outcome.TIME, _means(steady, _seconds)),
        uncached=compare(Outcome.COST, _means(scored, uncached)),
        requests=tuple(
            found
            for strategy in others
            if (found := _request_ratio(study, pairs, _means(scored, _requests), strategy))
        ),
    )


def _rounds(study: Study) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """An attempt counts as run if it has any record, even an outage."""
    recorded = {run.record.key for run in study.runs}
    unfinished = {key.attempt for key in study.schedule if key not in recorded}
    every = sorted({key.attempt for key in study.schedule})
    return tuple(a for a in every if a not in unfinished), tuple(sorted(unfinished))


@dataclass(frozen=True)
class Counted:
    """Pass rates over every scheduled attempt, so that a missing one counts as a failure."""

    rates: Values
    missing: int

    @classmethod
    def of(
        cls, study: Study, pairs: Set[Pair], rounds: Sequence[int], runs: Sequence[Run]
    ) -> Counted:
        passed = {run.record.key for run in runs if run.scored and run.grade.passed}
        scored = {run.record.key for run in runs if run.scored}
        grouped: dict[Pair, dict[str, list[Fraction]]] = defaultdict(lambda: defaultdict(list))
        keys = [
            key
            for key in study.schedule
            if key.attempt in rounds and (key.model, key.strategy) in pairs
        ]
        for key in keys:
            grouped[key.model, key.strategy][key.case_id].append(Fraction(key in passed))
        return cls(_average(grouped), sum(key not in scored for key in keys))


def _known(total: Total[Decimal]) -> Fraction | None:
    """A run with a request of unknown cost has no cost of its own."""
    return Fraction(total.known) if total.complete else None


def _seconds(run: Run) -> Fraction:
    return Fraction(Load.of(run.record).run_seconds)


def _requests(run: Run) -> Fraction:
    return Fraction(Load.of(run.record).target_requests)


def _means(runs: Iterable[Run], value: Callable[[Run], Fraction | None]) -> Values:
    grouped: dict[Pair, dict[str, list[Fraction]]] = defaultdict(lambda: defaultdict(list))
    for run in runs:
        key = run.record.key
        if (found := value(run)) is not None:
            grouped[key.model, key.strategy][key.case_id].append(found)
    return _average(grouped)


def _average(grouped: Mapping[Pair, Mapping[str, Sequence[Fraction]]]) -> Values:
    return {
        pair: {case_id: sum(v, Fraction(0)) / len(v) for case_id, v in cases.items()}
        for pair, cases in grouped.items()
    }


def _planned(
    study: Study, pairs: Set[Pair], outcome: Outcome, values: Values, strategy: StrategyId
) -> Planned:
    ratio = outcome is not Outcome.ACCURACY
    by_question: dict[str, list[tuple[Fraction, Fraction]]] = defaultdict(list)
    models, left_out = [], 0
    for model in _models_with(study, pairs, strategy):
        new, old = values.get((model, strategy), {}), values.get((model, REFERENCE), {})
        used = 0
        for case_id in sorted({key.case_id for key in study.schedule}):
            pair = new.get(case_id), old.get(case_id)
            if pair[0] is None or pair[1] is None or (ratio and not all(pair)):
                left_out += 1
                continue
            by_question[case_id].append((pair[0], pair[1]))
            used += 1
        if used:
            models.append(model)
    questions = [by_question[case_id] for case_id in sorted(by_question)]
    effect = _ratio_effect(questions) if ratio else _difference_effect(questions)
    return Planned(outcome, strategy, tuple(models), len(questions), left_out, effect)


def _models_with(study: Study, pairs: Set[Pair], strategy: StrategyId) -> list[str]:
    return [m for m in study.model_keys if {(m, strategy), (m, REFERENCE)} <= pairs]


def _unsupported(study: Study) -> set[Pair]:
    """Scheduled, but the provider refused every request of every run, as with too many tools.

    One answered request is enough to count the pair, and then its refused runs are failures.
    """
    refused: dict[Pair, bool] = {}
    for run in study.runs:
        if run.scored:
            pair = run.record.key.model, run.record.key.strategy
            usage = run.record.usage
            refused[pair] = refused.get(pair, True) and bool(usage) and all(map(rejected, usage))
    return {pair for pair, every in refused.items() if every}


def _difference_effect(questions: Sequence[Sequence[tuple[Fraction, Fraction]]]) -> Effect | None:
    means = [sum((new - old for new, old in q), Fraction(0)) / len(q) for q in questions]
    wide, narrow = paired_interval(means, DIFFERENCE_LEVEL), paired_interval(means, LEVEL)
    if wide is None or narrow is None:
        return None
    return Effect(wide.difference, wide.low, wide.high, narrow.low, narrow.high)


def _ratio_effect(questions: Sequence[Sequence[tuple[Fraction, Fraction]]]) -> Effect | None:
    if len(questions) < 2:
        return None
    means = [fmean(log(new / old) for new, old in q) for q in questions]
    drawn = drawn_estimates(means, fmean)
    wide, narrow = percentile_limits(drawn, DIFFERENCE_LEVEL), percentile_limits(drawn, LEVEL)
    return Effect(*map(Fraction, (fmean(means), *wide, *narrow)))


def _request_ratio(
    study: Study, pairs: Set[Pair], values: Values, strategy: StrategyId
) -> RequestRatio | None:
    """Each model's ratio of totals, then their geometric mean."""
    models = _models_with(study, pairs, strategy)
    questions = []
    for case_id in sorted({key.case_id for key in study.schedule}):
        both_sides: list[float] = []
        for model in models:
            new = values.get((model, strategy), {}).get(case_id)
            old = values.get((model, REFERENCE), {}).get(case_id)
            both = new is not None and old is not None
            both_sides += [float(new or 0) if both else 0.0, float(old or 0) if both else 0.0]
        questions.append(tuple(both_sides))

    def ratio(drawn: Sequence[tuple[float, ...]]) -> float:
        totals = [sum(column) for column in zip(*drawn, strict=True)]
        return fmean(log(totals[i] / totals[i + 1]) for i in range(0, len(totals), 2))

    try:
        estimate = ratio(questions)
    except ValueError, ZeroDivisionError:  # Some model sent nothing, or nothing was scored.
        return None
    try:
        low, high = percentile_limits(drawn_estimates(questions, ratio))
    except ValueError, ZeroDivisionError:
        return RequestRatio(strategy, exp(estimate), None, None)
    return RequestRatio(strategy, exp(estimate), exp(low), exp(high))


def _overview(
    study: Study, pairs: Set[Pair], runs: Sequence[Run], strategy: StrategyId
) -> Overview:
    def spent(model: str, wanted: StrategyId) -> Total[Decimal]:
        """Outages too, as in every other total."""
        usages = [
            usage
            for run in runs
            if (run.record.key.model, run.record.key.strategy) == (model, wanted)
            for usage in run.record.usage
        ]
        return total_cost(usages, study.prices[model], spend)

    mine = [run for run in runs if run.scored and run.record.key.strategy is strategy]
    passes: dict[str, list[bool]] = defaultdict(list)
    for run in mine:
        passes[run.record.key.model].append(run.grade.passed)
    totals = [spent(model, strategy) for model in study.model_keys]
    spends = [
        (spent(model, strategy).known, spent(model, REFERENCE).known)
        for model in _models_with(study, pairs, strategy)
    ]
    loads = [Load.of(run.record) for run in mine]
    return Overview(
        strategy=strategy,
        models=len(passes),
        pass_rate=fmean(fmean(values) for values in passes.values()) if passes else None,
        spend=Total(
            sum((t.known for t in totals), Decimal(0)),
            sum(t.requests for t in totals),
            sum(t.of for t in totals),
        ),
        spend_ratio=exp(fmean(log(new / old) for new, old in spends))
        if spends and all(new and old for new, old in spends)
        else None,
        seconds=spread(load.run_seconds for load in loads),
        requests=fmean(load.target_requests for load in loads) if loads else None,
    )


def wording(saving: Planned, accuracy: Planned | None) -> str | None:
    """The sentence the plan allows for a strategy that is cheaper or faster than the reference."""
    effect = saving.effect
    if effect is None or effect.uniform or not effect.differs or effect.estimate >= 0:
        return None
    word = "cheaper" if saving.outcome is Outcome.COST else "faster"
    start = f"{1 - exp(effect.estimate):.0%} {word}"
    found = accuracy.effect if accuracy else None
    if found is None:
        return f"{start}. Accuracy could not be compared"
    harmless, worse = found.low_95 > -ACCURACY_MARGIN, found.high_99 < 0
    if harmless and worse:
        return f"{start}, with a small loss of accuracy"
    if harmless:
        return f"{start}, with no meaningful loss of accuracy"
    if worse:
        return f"{start}, but less accurate"
    return f"{start}. A meaningful loss of accuracy was not ruled out"
