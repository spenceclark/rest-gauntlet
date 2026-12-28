"""Compares Code Mode with whole API responses (F2) with F and E. See its plan in
docs/code-mode-full-responses.md. Prints totals only, never a question's ID.

uv run python scripts/compare_full_responses.py --before SCORED SCORED-FRONTIER --after F2 \
    [--grades GRADES ...]
"""

import argparse
import random
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from statistics import fmean, median

from rest_gauntlet.analysis.measures import (
    run_seconds,
    sent_requests,
    spend,
    total_cost,
    uncached_equivalent,
)
from rest_gauntlet.benchmark.setup import load_models
from rest_gauntlet.contracts import GatewayOutcome, LimitName, RunOutcome, RunRecord
from rest_gauntlet.contracts.usage import RequestUsage
from rest_gauntlet.evaluation.grading import Grade
from rest_gauntlet.runner import PriceTable

CAP = 24_000
DRAWS = 10_000
type Pair = tuple[str, str]
"""Question and model."""


def read(folders: Collection[Path]) -> list[RunRecord]:
    """Every run except outages, which have a replacement."""
    records = [
        RunRecord.model_validate_json(line)
        for folder in folders
        for line in (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    return [r for r in records if r.outcome is not RunOutcome.INFRASTRUCTURE_ERROR]


def long(record: RunRecord) -> int:
    """Responses over the cap. F's scripts got them shortened, and F2's got them whole."""
    return sum((event.body_bytes or 0) > CAP for event in record.gateway_events)


def measures(costs: Callable[[RunRecord, bool], float]) -> dict[str, Callable[[RunRecord], float]]:
    return {
        "Requests to InvenTree": lambda r: len(sent_requests(r)),
        "Runs that hit the request limit": lambda r: r.exhausted_limit is LimitName.TARGET_REQUESTS,
        "Runs that hit any limit": lambda r: r.exhausted_limit is not None,
        "Responses over 24,000 bytes": long,
        "Responses shortened": lambda r: sum(e.truncated for e in r.gateway_events),
        "API requests that timed out": lambda r: sum(
            e.outcome is GatewayOutcome.TIMEOUT for e in r.gateway_events
        ),
        "MB read from InvenTree": lambda r: sum(e.body_bytes or 0 for e in r.gateway_events) / 1e6,
        "Tool results cut for the model": lambda r: sum(
            "--- TRUNCATED ---" in (call.result or "") for call in r.tool_calls
        ),
        "Tool calls": lambda r: len(r.tool_calls),
        "Model requests": lambda r: len(r.usage),
        "Cost, US cents": lambda r: 100 * costs(r, False),
        "Cost without caching, US cents": lambda r: 100 * costs(r, True),
        "Seconds": run_seconds,
    }


def averages(
    records: Collection[RunRecord], strategy: str, measure: Callable[[RunRecord], float]
) -> dict[Pair, float]:
    """The mean over attempts for each question and model."""
    found: dict[Pair, list[float]] = defaultdict(list)
    for record in records:
        if record.key.strategy == strategy:
            found[record.key.case_id, record.key.model].append(float(measure(record)))
    return {pair: fmean(values) for pair, values in found.items()}


def interval(
    new: Mapping[Pair, float], old: Mapping[Pair, float], *, ratio: bool
) -> tuple[float, float] | None:
    """95%, from redrawing whole questions."""
    by_question: dict[str, list[Pair]] = defaultdict(list)
    for pair in new:
        by_question[pair[0]].append(pair)
    sums = [
        (sum(new[p] for p in pairs), sum(old[p] for p in pairs), len(pairs))
        for pairs in by_question.values()
    ]
    rng = random.Random(1)
    draws = []
    for _ in range(DRAWS):
        a, b, n = map(sum, zip(*rng.choices(sums, k=len(sums)), strict=True))
        if ratio and not b:
            return None
        draws.append(a / b if ratio else (a - b) / n)
    draws.sort()
    return draws[int(0.025 * DRAWS)], draws[int(0.975 * DRAWS)]


def table(
    title: str,
    before: Collection[RunRecord],
    after: Collection[RunRecord],
    use: dict[str, Callable[[RunRecord], float]],
) -> None:
    print(f"\n## {title}\n")
    print("| Mean per run | E | F | F2 | F2 against F, 95% interval |\n|---|---|---|---|---|")
    for name, measure in use.items():
        e, f = averages(before, "E", measure), averages(before, "F", measure)
        f2 = averages(after, "F2", measure)
        if set(f) != set(f2) or set(e) != set(f):
            raise SystemExit(f"{title}: the questions and models do not match")
        share = name.startswith(("Runs that", "Passed"))
        change = "none in F"
        if share:
            found = interval(f2, f, ratio=False)
            assert found is not None
            points = 100 * (fmean(f2.values()) - fmean(f.values()))
            change = f"{points:+.1f} points ({100 * found[0]:+.1f} to {100 * found[1]:+.1f})"
        elif sum(f.values()):
            change = f"x{sum(f2.values()) / sum(f.values()):.2f}"
            if found := interval(f2, f, ratio=True):
                change += f" ({found[0]:.2f} to {found[1]:.2f})"
        cells = [fmean(values.values()) for values in (e, f, f2)]
        shown = [f"{100 * c:.1f}%" if share else f"{c:.2f}" for c in cells]
        print(f"| {name} | {' | '.join(shown)} | {change} |")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before", type=Path, nargs="+", required=True)
    parser.add_argument("--after", type=Path, nargs="+", required=True)
    parser.add_argument("--grades", type=Path, nargs="+", default=[], help="for all the folders")
    args = parser.parse_args()
    after = read(args.after)
    chosen = {(r.key.case_id, r.key.model) for r in after}
    before = [r for r in read(args.before) if (r.key.case_id, r.key.model) in chosen]

    models = load_models(Path("config/models.toml"))
    prices = PriceTable.load(Path("config/prices.toml"))

    def cost(record: RunRecord, uncached: bool) -> float:
        usage: list[RequestUsage] = list(record.usage)
        how = uncached_equivalent if uncached else spend
        return float(total_cost(usage, prices.find(models[record.key.model]), how).known)

    use = measures(cost)
    if args.grades:
        lines = [x for path in args.grades for x in path.read_text("utf-8").splitlines()]
        passed = {g.record_id: g.passed for g in map(Grade.model_validate_json, lines)}
        use = {"Passed": lambda r: passed[r.record_id], **use}

    hit = {
        r.key.case_id
        for r in before
        if r.key.strategy == "F" and r.exhausted_limit is LimitName.TARGET_REQUESTS
    }
    frontier = {"opus-5.6", "sol-6.2"}
    groups: list[tuple[str, Callable[[RunRecord], bool]]] = [
        ("All models", lambda r: True),
        ("The five smaller models", lambda r: r.key.model not in frontier),
        ("Opus and Sol", lambda r: r.key.model in frontier),
        (f"The {len(hit)} questions where F hit the request limit", lambda r: r.key.case_id in hit),
        ("The other questions", lambda r: r.key.case_id not in hit),
        *[
            (name, lambda r, name=name: r.key.model == name)
            for name in models
            if any(r.key.model == name for r in after)
        ],
    ]
    print(
        "# Code Mode with whole API responses\n\nExploratory. See docs/code-mode-full-responses.md"
    )
    for title, wanted in groups:
        old, new = [r for r in before if wanted(r)], [r for r in after if wanted(r)]
        if new:
            table(title, old, new, use)
    print("\n## Median seconds of a run\n")
    for name, records in (("E", before), ("F", before), ("F2", after)):
        print(f"- {name}: {median(run_seconds(r) for r in records if r.key.strategy == name):.1f}")


if __name__ == "__main__":
    main()
