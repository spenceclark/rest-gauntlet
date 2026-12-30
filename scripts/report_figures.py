"""The figures that docs/benchmark-report.md recalculates from the run records. Totals only.

It prints work done in each run for every strategy, ratios for a typical question for Opus and Sol,
the requests behind Code Mode's limit failures and in F2, what a run cost in E and F2 for each
model, the reasoning each model used, how well prompt caching worked, the head-to-head with the
whole API document, and what every paid schedule cost. It reads no answer key, and prints no
question.
"""

import json
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from math import ceil, exp, log
from pathlib import Path
from random import Random
from statistics import mean, median
from typing import Any

from compare_full_responses import averages, interval, read

from rest_gauntlet.analysis.measures import run_seconds, spend, total_cost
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
# Every first request ends with the question and its answer format, which take at least this many
# tokens. The rest of the shortest one is the part that all runs share.
SHORTEST_QUESTION = 150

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


def print_reasoning(records: list[Row]) -> None:
    groups: dict[str, list[Row]] = defaultdict(list)
    for record in records:
        groups[record["key"]["model"]].append(record)
    for model, group in groups.items():
        used = [total(record, "reasoning_tokens") for record in group]
        output = sum(total(record, "output_tokens") for record in group)
        print(
            f"{model}: {median(used):.0f} reasoning tokens in the median run,",
            f"{sum(used) / output:.0%} of output, none in {used.count(0)} of {len(used)} runs",
        )


def print_caching(records: list[Row]) -> None:
    """First requests that read an earlier run's cache, and the most that perfect caching saves.

    Perfect means that each request reads everything the one before it sent, and that a first
    request reads the shared part. Providers' minimum lengths make some of that impossible.
    """
    models = load_models(Path("config/models.toml"))
    prices = PriceTable.load(Path("config/prices.toml"))
    groups: dict[tuple[str, str], list[list[Row]]] = defaultdict(list)
    for record in records:
        known = [usage for usage in record["usage"] if usage["cache_read_tokens"] is not None]
        if known and known[0] is record["usage"][0]:
            groups[record["key"]["model"], record["key"]["strategy"]].append(known)
    spent: dict[tuple[str, str], float] = {}
    saved: dict[tuple[str, str], float] = {}
    for (model, strategy), runs in sorted(groups.items()):
        price = prices.find(models[model])
        shared = min(sum(run[0][f] or 0 for f in INPUTS) for run in runs) - SHORTEST_QUESTION
        paid = extra = 0.0
        for run in runs:
            expected = shared
            for usage in run:
                sizes = [usage[field] or 0 for field in INPUTS]
                rates = price.rates_for(sum(sizes))
                write = float(rates.cache_write_5m or rates.cache_write_30m or rates.input)
                read, fresh = float(rates.cache_read), float(rates.input)
                written = sum(sizes[2:])
                output = (usage["output_tokens"] or 0) * float(rates.output)
                paid += sizes[0] * fresh + sizes[1] * read + written * write + output
                missed = max(0, expected - sizes[1])
                extra += missed * ((write if written else fresh) - read)
                expected = sum(sizes)
        hits = sum(run[0]["cache_read_tokens"] > 0 for run in runs)
        spent[model, strategy] = paid / len(runs) / 1e4
        saved[model, strategy] = extra / len(runs) / 1e4
        print(
            f"{model} {strategy}: {hits} of {len(runs)} first requests read the cache,",
            f"{paid / len(runs) / 1e4:.3f} cents, at least {(paid - extra) / len(runs) / 1e4:.3f}",
            f"with perfect caching ({extra / paid:.0%} less)",
        )
    names = sorted({model for model, _ in spent})
    for model in names:
        pairs = [pair for pair in spent if pair[0] == model]
        share = sum(saved[pair] for pair in pairs) / sum(spent[pair] for pair in pairs)
        print(f"{model}: at most {share:.0%} of its cost was avoidable")
    for strategy in sorted({strategy for _, strategy in spent}):
        now = [spent[model, strategy] for model in names]
        best = [spent[model, strategy] - saved[model, strategy] for model in names]
        base = [spent[model, "B"] for model in names]
        ideal = [spent[model, "B"] - saved[model, "B"] for model in names]
        print(
            f"{strategy}: {mean(now):.3f} cents on average, {mean(best):.3f} with perfect caching.",
            f"Against B, averaged over models: {ratio(now, base):.2f} and {ratio(best, ideal):.2f}",
        )


def print_whole_document() -> None:
    price = PriceTable.load(Path("config/prices.toml")).find(
        load_models(Path("config/models.toml"))["astra-6.3-high"]
    )
    runs: dict[str, dict[str, RunRecord]] = defaultdict(dict)
    for record in read([RUNS / "scored-whole-spec"]):
        runs[record.key.strategy][record.key.case_id] = record
    prompt, code = runs["A-ALL"], runs["F-ALL"]
    measures: dict[str, Callable[[RunRecord], float]] = {
        "cheaper": lambda r: float(total_cost(r.usage, price, spend).known),
        "faster without waits": run_seconds,
        "faster with waits": lambda r: run_seconds(r) + r.paced_seconds,
    }
    for name, measure in measures.items():
        wins = sum(measure(code[case]) < measure(prompt[case]) for case in prompt)
        means = [mean(map(measure, side.values())) for side in (prompt, code)]
        print(
            f"F-ALL {name} on {wins} of {len(prompt)}. A-ALL {means[0]:.4g}, F-ALL {means[1]:.4g}"
        )
    for strategy, side in runs.items():
        first = [r.usage[0].cache_read_tokens or 0 for r in side.values()]
        silent = sum(not any(u.reasoning_tokens for u in r.usage) for r in side.values())
        waited = sum(r.paced_seconds > 0 for r in side.values())
        extra = price.rates.cache_write_30m - price.rates.cache_read
        print(
            f"{strategy}: {sum(n > 0 for n in first)} first requests read the cache.",
            f"Writing that instead: ${mean(first) * float(extra) / 1e6:.2f} more.",
            f"{silent} runs without reasoning, {waited} paced",
        )


def ratio(these: list[float], those: list[float]) -> float:
    return exp(mean(log(one / other) for one, other in zip(these, those, strict=True)))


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
    print_reasoning(smaller + larger)
    print_caching(smaller)
    print_caching(larger)
    print_whole_document()
    print_spend()


if __name__ == "__main__":
    main()
