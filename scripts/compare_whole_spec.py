"""Compares the two strategies that get the whole API document. See its plan in
docs/full-spec-head-to-head.md.

uv run python scripts/compare_whole_spec.py DIR [--grades CORRECTED [FROZEN]]
"""

import argparse
import random
from collections.abc import Callable
from pathlib import Path
from statistics import fmean, median

from rest_gauntlet.analysis.measures import (
    run_seconds,
    sent_requests,
    spend,
    total_cost,
    uncached_equivalent,
)
from rest_gauntlet.benchmark.preflight import input_tokens
from rest_gauntlet.benchmark.setup import load_models
from rest_gauntlet.contracts import GatewayOutcome, RunOutcome, RunRecord, UsageRecord
from rest_gauntlet.evaluation.grading import Grade
from rest_gauntlet.runner import PriceTable

FIRST, SECOND = "A-ALL", "F-ALL"
LONG = 272_000
DRAWS = 10_000
type Measure = Callable[[RunRecord], float]


def tokens(name: str) -> Measure:
    return lambda r: sum(getattr(usage, name) or 0 for usage in r.usage)


def all_input(usage: UsageRecord) -> int:
    return input_tokens(usage) or 0


def show(value: float) -> str:
    return f"{value:,.0f}" if value >= 1000 else f"{value:.3g}"


def interval(pairs: list[tuple[float, float]], *, ratio: bool) -> str:
    """95%, from redrawing questions."""
    rng = random.Random(1)
    draws = []
    for _ in range(DRAWS):
        a, f = map(sum, zip(*rng.choices(pairs, k=len(pairs)), strict=True))
        if ratio and not a:
            return ""
        draws.append(f / a if ratio else 100 * (f - a) / len(pairs))
    draws.sort()
    low, high = draws[int(0.025 * DRAWS)], draws[int(0.975 * DRAWS)]
    return f" ({low:.2f} to {high:.2f})" if ratio else f" ({low:+.0f} to {high:+.0f})"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--grades", type=Path, nargs="+", default=[], help="corrected, then frozen")
    args = parser.parse_args()
    lines = (args.directory / "records.jsonl").read_text("utf-8").splitlines()
    every = [RunRecord.model_validate_json(line) for line in lines]
    latest = {r.key: r for r in every}
    runs = {
        name: {
            key.case_id: r
            for key, r in latest.items()
            if key.strategy == name and r.outcome is not RunOutcome.INFRASTRUCTURE_ERROR
        }
        for name in (FIRST, SECOND)
    }
    shared = sorted(runs[FIRST].keys() & runs[SECOND].keys())
    price = PriceTable.load(Path("config/prices.toml")).find(
        load_models(Path("config/models.toml"))[every[0].key.model]
    )

    def cost(how: Callable[..., object]) -> Measure:
        return lambda r: float(total_cost(r.usage, price, how).known)  # type: ignore[arg-type]

    table: dict[str, Measure] = {
        "Cost, USD": cost(spend),
        "Cost without caching, USD": cost(uncached_equivalent),
        "Seconds": run_seconds,
        "Input tokens": lambda r: sum(map(all_input, r.usage)),
        "... read from cache": tokens("cache_read_tokens"),
        "... written to cache": tokens("cache_write_30m_tokens"),
        "Output tokens": tokens("output_tokens"),
        "... reasoning": tokens("reasoning_tokens"),
        "Requests to InvenTree": lambda r: len(sent_requests(r)),
        "Requests refused": lambda r: sum(
            e.outcome is GatewayOutcome.DENIED for e in r.gateway_events
        ),
        "MB read from InvenTree": lambda r: sum(e.body_bytes or 0 for e in r.gateway_events) / 1e6,
        "Model requests": lambda r: len(r.usage),
        "... above 272,000 input tokens": lambda r: sum(all_input(u) > LONG for u in r.usage),
        "Tool calls": lambda r: len(r.tool_calls),
        "Seconds paced, not in the time": lambda r: r.paced_seconds,
        "Largest tool result, characters": lambda r: max(
            (len(c.result or "") for c in r.tool_calls), default=0
        ),
    }
    print(
        f"{len(shared)} questions with a run in both. {len(every) - len(latest)} runs replaced.\n"
    )
    print(f"| Mean per run | {FIRST} | {SECOND} | {SECOND} over {FIRST}, 95% interval |")
    print("|---|---:|---:|---|")
    for path, key in zip(args.grades, ("corrected key", "frozen key"), strict=False):
        found = map(Grade.model_validate_json, path.read_text("utf-8").splitlines())
        passed = {g.record_id: g.passed for g in found}
        pairs = [
            (float(passed[runs[FIRST][c].record_id]), float(passed[runs[SECOND][c].record_id]))
            for c in shared
        ]
        a, f = (sum(side) for side in zip(*pairs, strict=True))
        points = 100 * (f - a) / len(pairs)
        print(
            f"| Passed, {key} | {a:.0f} of {len(pairs)} | {f:.0f} of {len(pairs)} "
            f"| {points:+.0f} points{interval(pairs, ratio=False)} |"
        )
        for c, (x, y) in zip(shared, pairs, strict=True):
            if x != y:
                print(f"|   {c} | {x:.0f} | {y:.0f} | |")
    for name, measure in table.items():
        pairs = [(measure(runs[FIRST][c]), measure(runs[SECOND][c])) for c in shared]
        a, f = (fmean(side) for side in zip(*pairs, strict=True))
        change = f"x{f / a:.2f}{interval(pairs, ratio=True)}" if a else ""
        print(f"| {name} | {show(a)} | {show(f)} | {change} |")

    print(f"\n| Median and largest | {FIRST} | {SECOND} |\n|---|---:|---:|")
    for name in ("Cost, USD", "Seconds", "Requests to InvenTree", "Model requests"):
        cells = []
        for strategy in (FIRST, SECOND):
            values = [table[name](runs[strategy][c]) for c in shared]
            cells.append(f"{median(values):,.3f}, {max(values):,.3f}")
        print(f"| {name} | {' | '.join(cells)} |")
    print("\nHow runs ended:")
    for strategy in (FIRST, SECOND):
        endings: dict[str, int] = {}
        for r in runs[strategy].values():
            ending = f"{r.outcome} {r.exhausted_limit or ''}".strip()
            endings[ending] = endings.get(ending, 0) + 1
        print(f"- {strategy}: {endings}")
    total = sum(total_cost(r.usage, price, spend).known for r in every)
    print(f"\nKnown cost of every run, outages included: ${total:.2f}")


if __name__ == "__main__":
    main()
