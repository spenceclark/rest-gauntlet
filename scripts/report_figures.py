"""The figures that docs/benchmark-report.md recalculates from the run records. Totals only.

It prints work done in each run for every strategy, ratios for a typical question for Opus and Sol,
the requests behind Code Mode's limit failures and in F2, what a run cost in E and F2 for each
model, and what every paid schedule cost. It reads no answer key, and prints no question.
"""

import json
from collections import defaultdict
from datetime import datetime
from math import ceil, exp, log
from pathlib import Path
from random import Random
from statistics import mean, median
from typing import Any

from compare_full_responses import averages, interval, read

from rest_gauntlet.analysis.measures import spend, total_cost
from rest_gauntlet.benchmark.setup import load_models
from rest_gauntlet.contracts import RunRecord
from rest_gauntlet.runner import PriceTable

RUNS = Path.home() / ".rest-gauntlet/runs"
INPUTS = (
    "uncached_input_tokens",
    "cache_read_tokens",
    "cache_write_5m_tokens",
    "cache_write_30m_tokens",
    "cache_write_1h_tokens",
)
# USD per million tokens, in the order of INPUTS, then output. From config/prices.toml at 29b43c5.
# No Sol request passed 272,000 input tokens, where its price rises. This is checked below.
PRICES = {"opus-5.6": (4, 0.2, 5, 0, 8, 20), "sol-6.2": (2, 0.1, 0, 2.5, 0, 10)}
REDRAWS = 20_000

type Row = dict[str, Any]


def current_records(run: str) -> list[Row]:
    with (RUNS / run / "records.jsonl").open(encoding="utf8") as lines:
        records = [json.loads(line) for line in lines]
    replaced = {record["replaces"] for record in records}
    return [record for record in records if record["record_id"] not in replaced]


def total(record: Row, field: str) -> int:
    return sum(usage[field] or 0 for usage in record["usage"])


def sent_events(record: Row) -> list[Row]:
    return [event for event in record["gateway_events"] if event["outcome"] != "denied"]


def requests_sent(record: Row) -> int:
    return len(sent_events(record))


def shortened(record: Row) -> int:
    return sum(event["truncated"] for event in sent_events(record))


def seconds(record: Row) -> float:
    start, end = (datetime.fromisoformat(record[f"{at}_at"]) for at in ("started", "finished"))
    return (end - start).total_seconds()


def cost(record: Row) -> float:
    model = record["key"]["model"]
    for usage in record["usage"]:
        if model == "sol-6.2" and sum(usage[field] or 0 for field in INPUTS) > 272_000:
            raise ValueError("a request at the long-context price")
    fields = (*INPUTS, "output_tokens")
    pairs = zip(fields, PRICES[model], strict=True)
    return sum(total(record, field) * price for field, price in pairs) / 1e6


def print_work(name: str, records: list[Row]) -> None:
    groups: dict[str, list[Row]] = defaultdict(list)
    for record in records:
        groups[record["key"]["strategy"]].append(record)
    for strategy, group in sorted(groups.items()):
        read = sum(total(r, "cache_read_tokens") for r in group)
        given = sum(total(r, field) for r in group for field in INPUTS)
        sent = sorted(requests_sent(r) for r in group)
        print(
            f"{name} {strategy}: {mean(len(r['usage']) for r in group):.1f} model requests,",
            f"{given / len(group):,.0f} input tokens, {read / given:.0%} cached,",
            f"{total_mean(group, 'output_tokens'):,.0f} output tokens,",
            f"InvenTree requests {median(sent):g} / {sent[ceil(0.95 * len(sent)) - 1]}",
            f"/ {mean(sent):.1f} (median / p95 / mean)",
        )


def total_mean(group: list[Row], field: str) -> float:
    return mean(total(record, field) for record in group)


def print_ratio(records: list[Row], model: str, first: str, second: str) -> None:
    by_strategy: dict[str, dict[str, Row]] = defaultdict(dict)
    for record in records:
        if record["key"]["model"] == model:
            by_strategy[record["key"]["strategy"]][record["key"]["case_id"]] = record
    one, other = by_strategy[first], by_strategy[second]
    for name, measure in (("cost", cost), ("time", seconds)):
        logs = [log(measure(one[case]) / measure(other[case])) for case in one]
        rng = Random(1)
        draws = sorted(mean(rng.choices(logs, k=len(logs))) for _ in range(REDRAWS))
        low, high = draws[REDRAWS // 40], draws[-REDRAWS // 40]
        ratio_of_means = mean(map(measure, one.values())) / mean(map(measure, other.values()))
        print(
            f"{model} {first} against {second}, {name}: typical {exp(mean(logs)):.2f}",
            f"({exp(low):.2f} to {exp(high):.2f}), ratio of means {ratio_of_means:.2f},",
            f"lower on {sum(x < 0 for x in logs)} of {len(logs)}",
        )


def print_limit_failures(smaller: list[Row], larger: list[Row]) -> None:
    ended = [r for r in smaller + larger if r["exhausted_limit"] == "target_requests"]
    cases = {r["key"]["case_id"] for r in ended}
    print(f"{len(ended)} runs used up the requests, on {len(cases)} questions")
    for r in ended:
        stock = sum(event["path"] == "/api/stock/" for event in sent_events(r))
        print(f"  {r['key']['model']} {r['key']['strategy']}: {stock} to the stock list,", end=" ")
        print(f"{shortened(r)} shortened")
    for strategy in "EF":
        group = [r for r in smaller if r["key"]["strategy"] == strategy]
        on_cases = sum(requests_sent(r) for r in group if r["key"]["case_id"] in cases)
        every = sum(map(requests_sent, group))
        print(
            f"Smaller five {strategy}: {every} requests, {sum(map(shortened, group))} shortened,",
            f"{on_cases} on those questions, {every - on_cases} on the rest",
        )


def print_full_responses(before: list[Row], after: list[Row]) -> None:
    """Requests for E, F and F2, averaging attempts for each question and model first."""
    for strategy, records in (("E", before), ("F", before), ("F2", after)):
        groups: dict[tuple[str, str], list[int]] = defaultdict(list)
        for r in records:
            if r["key"]["strategy"] == strategy:
                groups[r["key"]["model"], r["key"]["case_id"]].append(requests_sent(r))
        models = sorted({model for model, _ in groups})
        each = {m: mean(mean(v) for (model, _), v in groups.items() if model == m) for m in models}
        print(f"{strategy}, all seven models: {mean(each.values()):.2f} requests,", end=" ")
        print(", ".join(f"{model} {value:.2f}" for model, value in each.items()))


def print_cost_by_model() -> None:
    """US cents for a run in E and F2, averaging attempts for each question and model first."""
    models = load_models(Path("config/models.toml"))
    prices = PriceTable.load(Path("config/prices.toml"))

    def cents(record: RunRecord) -> float:
        found = total_cost(record.usage, prices.find(models[record.key.model]), spend)
        if found.requests != found.of:
            raise ValueError("a request of unknown cost")
        return 100 * float(found.known)

    before = [r for r in read([RUNS / "scored", RUNS / "scored-frontier"]) if r.key.strategy == "E"]
    tools, whole = averages(before, "E", cents), averages(read([RUNS / "scored-f2"]), "F2", cents)
    names = sorted({model for _, model in whole})
    groups = {name: [name] for name in names}
    groups |= {"all": names, "all but Opus": [name for name in names if name != "opus-5.6"]}
    saved = {}
    for title, group in groups.items():
        old = {pair: value for pair, value in tools.items() if pair[1] in group}
        new = {pair: whole[pair] for pair in old}
        e, f2 = mean(old.values()), mean(new.values())
        saved[title] = sum(old.values()) - sum(new.values())
        low, high = interval(new, old, ratio=True) or (0, 0)
        print(
            f"Cents, {title}: E {e:.3f}, F2 {f2:.3f}, {f2 / e - 1:+.1%} (x{low:.2f} to {high:.2f})"
        )
    print(f"Opus is {saved['opus-5.6'] / saved['all']:.1%} of the net saving")


def print_spend() -> None:
    ledger = unknown = 0.0
    for journal in sorted(RUNS.glob("*/spend.jsonl")):
        with journal.open(encoding="utf8") as lines:
            last = {entry["request"]: entry for entry in map(json.loads, lines)}
        amounts = [(float(e["usd"]), e.get("basis") in (None, "worst_case")) for e in last.values()]
        spent = sum(usd for usd, _ in amounts)
        ledger += spent
        unknown += sum(usd for usd, is_unknown in amounts if is_unknown)
        print(f"{journal.parent.name}: ${spent:.4f}")
    print(f"All: ${ledger:.2f} by the ledgers, ${ledger - unknown:.2f} known")


def main() -> None:
    smaller = current_records("scored")
    print_work("Smaller five", smaller)
    larger = current_records("scored-frontier")
    for model in PRICES:
        print_work(model, [r for r in larger if r["key"]["model"] == model])
    for model in PRICES:
        for pair in ("FE", "EB"):
            print_ratio(larger, model, *pair)
    print_limit_failures(smaller, larger)
    print_full_responses(smaller + larger, current_records("scored-f2"))
    print_cost_by_model()
    print_spend()


if __name__ == "__main__":
    main()
