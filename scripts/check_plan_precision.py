"""How precise the scored run's comparisons may be, from the pilots' stored runs.

Run with `uv run python scripts/check_plan_precision.py RUNS`, where RUNS holds the pilots. It
takes about two minutes, calls nothing and changes nothing. docs/analysis-plan.md uses its results.

It treats the 20 pilot questions as the whole population and draws studies of 40 questions from it.
That gives the range an estimate would fall in, and how often a bootstrap interval made from one
study contains the population's value. The pilots tried each question once, so the attempts cannot
be modelled, and three of them should make the scored run a little more precise than this.
"""

import random
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from math import exp, log
from pathlib import Path
from statistics import NormalDist

from rest_gauntlet.analysis.data import ModelTable
from rest_gauntlet.contracts import GatewayOutcome
from rest_gauntlet.evaluation.grading import Grade
from rest_gauntlet.evaluation.regrade import read_records
from rest_gauntlet.runner import PriceTable, estimated_cost

PILOTS = ("pilot-stage-1", "pilot-stage-2", "pilot-hard")
REFERENCE, OTHERS = "B", "ACDEF"
OUTCOMES = ("accuracy", "cost", "time", "requests")
QUESTIONS, STUDIES, RESAMPLES = 40, 400, 1_000
MARGIN, HALF_WIDTH = 5, 4.5
"""Points of accuracy. The half width is that of the 95% ranges for A and E."""

type Pair = tuple[float, float]
type Question = tuple[Pair, ...]
"""For each model, the value for the reference strategy and for the other one."""


def difference(questions: Sequence[Question]) -> float:
    """Points of accuracy, averaged over questions and models."""
    pairs = [pair for question in questions for pair in question]
    return 100 * sum(new - old for old, new in pairs) / len(pairs)


def typical_ratio(questions: Sequence[Question]) -> float:
    """The geometric mean of the ratio for each question and model."""
    pairs = [pair for question in questions for pair in question]
    return exp(sum(log(new / old) for old, new in pairs) / len(pairs))


def total_ratio(questions: Sequence[Question]) -> float:
    """Each model's ratio of totals, then their geometric mean."""
    by_model = list(zip(*questions, strict=True))
    logs = [log(sum(new for _, new in m) / sum(old for old, _ in m)) for m in by_model]
    return exp(sum(logs) / len(logs))


STATISTICS: dict[str, Callable[[Sequence[Question]], float]] = {
    "difference": difference,
    "typical": typical_ratio,
    "total": total_ratio,
}


def load(runs: Path) -> dict[tuple[str, str, str, str], float]:
    """The value of each outcome, by outcome, model, strategy and question."""
    models = {model.key: model for model in ModelTable.load(Path("config/models.toml")).model}
    prices = PriceTable.load(Path("config/prices.toml"))
    values = {}
    for pilot in PILOTS:
        lines = (runs / pilot / "grades.jsonl").read_text(encoding="utf-8").splitlines()
        grades = {grade.record_id: grade for grade in map(Grade.model_validate_json, lines)}
        for record in read_records([runs / pilot / "records.jsonl"]):
            grade, key = grades[record.record_id], record.key
            if grade.superseded_by:
                continue
            price = prices.find(models[key.model])
            costs = [
                cost
                for usage in record.usage
                if (cost := usage.provider_cost or estimated_cost(usage, price)) is not None
            ]
            sent = [e for e in record.gateway_events if e.outcome is not GatewayOutcome.DENIED]
            found = (
                float(grade.passed),
                float(sum(costs)),
                (record.finished_at - record.started_at).total_seconds(),
                float(len(sent)),
            )
            for outcome, value in zip(OUTCOMES, found, strict=True):
                values[outcome, key.model, key.strategy.value, key.case_id] = value
    return values


def check(
    outcome: str, other: str, statistic: str, population: Sequence[Question]
) -> tuple[str, str, str, list[float], list[float]]:
    measure = STATISTICS[statistic]
    rng = random.Random(f"{outcome}{other}{statistic}")
    drawn = sorted(measure(rng.choices(population, k=QUESTIONS)) for _ in range(4_000))
    truth, hits = measure(population), [0, 0]
    for _ in range(STUDIES):
        study = rng.choices(population, k=QUESTIONS)
        means = sorted(measure(rng.choices(study, k=QUESTIONS)) for _ in range(RESAMPLES))
        for index, tail in enumerate((5, 25)):
            hits[index] += means[tail - 1] <= truth <= means[-tail]
    values = [truth, drawn[19], drawn[-20], drawn[99], drawn[-100]]
    return outcome, other, statistic, values, [100 * hit / STUDIES for hit in hits]


def print_chances() -> None:
    """If two strategies were truly equal, how often a study would say so."""
    for attempts, label in ((1, "attempts add nothing"), (3, "attempts remove all they can")):
        error = HALF_WIDTH / attempts**0.5 / NormalDist().inv_cdf(0.975)
        clear = NormalDist().cdf((MARGIN - HALF_WIDTH / attempts**0.5) / error)
        print(f"{label}: tie {2 * clear - 1:.0%}, no meaningful loss {clear:.0%}")


def main() -> None:
    values = load(Path(sys.argv[1]).expanduser())
    models = sorted({key[1] for key in values})
    cases = sorted({key[3] for key in values})
    jobs = []
    for outcome, other in product(OUTCOMES, OTHERS):
        population = [
            tuple(
                (values[outcome, m, REFERENCE, case], values[outcome, m, other, case])
                for m in models
            )
            for case in cases
        ]
        choices = {"accuracy": ["difference"], "requests": ["total"]}
        for statistic in choices.get(outcome, ["typical", "total"]):
            jobs.append((outcome, other, statistic, population))
    print(f"{len(cases)} questions, {len(models)} models")
    print("| Outcome | Pair | Measure | Pilot | 99% range | 95% range | Coverage of 99% / 95% |")
    print("|---|---|---|---:|---:|---:|---:|")
    with ProcessPoolExecutor() as pool:
        for outcome, other, statistic, found, coverage in pool.map(check, *zip(*jobs, strict=True)):
            digits = 1 if statistic == "difference" else 2
            pilot, low99, high99, low95, high95 = (f"{value:.{digits}f}" for value in found)
            print(
                f"| {outcome} | {other} / {REFERENCE} | {statistic} | {pilot} "
                f"| {low99} to {high99} | {low95} to {high95} "
                f"| {coverage[0]:.1f}% / {coverage[1]:.1f}% |"
            )
    print_chances()


if __name__ == "__main__":
    main()
