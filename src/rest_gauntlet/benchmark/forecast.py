"""Cost and duration of a larger schedule, from the runs of a pilot.

For a model that ran, the forecast scales what its runs cost. For a model that did not, it prices
the token counts of the runs we have at that model's rates. That says what the same work would
cost there, not how the other model would behave.
"""

import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise
from statistics import mean

from rest_gauntlet.analysis.measures import rejected
from rest_gauntlet.contracts import ModelConfig, Route, RunOutcome, RunRecord, StrategyId
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.contracts.usage import UsageRecord
from rest_gauntlet.runner import PriceTable, estimated_cost, uncached_equivalent
from rest_gauntlet.runner.pricing import Price

from .preflight import input_tokens, spend

_RESAMPLES = 2000
_WRITE_FIELD = {
    Route.OPENAI: "cache_write_30m_tokens",
    Route.ANTHROPIC: "cache_write_5m_tokens",
    Route.OPENROUTER: "cache_write_5m_tokens",
}


class Size(Contract):
    """The schedule to forecast."""

    questions: int
    attempts: int
    concurrency: int

    @property
    def runs(self) -> int:
        """For one model and strategy."""
        return self.questions * self.attempts


@dataclass(frozen=True)
class Row:
    model: str
    strategy: StrategyId
    runs: int
    """How many runs the figures come from, without outages."""
    cost_per_run: Decimal
    cost: Decimal
    uncached_cost: Decimal
    seconds_per_run: float
    unknown_costs: int
    """Requests left out of the cost. With any, the cost is a minimum."""
    outages: int


@dataclass(frozen=True)
class Projection:
    """Another model's bill for the tokens of `source`'s runs."""

    model: str
    source: str
    strategy: StrategyId
    low: Decimal
    """Every run finds its stable instructions in the cache."""
    high: Decimal
    """No run does. Later requests still read what the run itself cached."""
    long_context_requests: int
    requests: int


@dataclass(frozen=True)
class Forecast:
    size: Size
    rows: tuple[Row, ...]
    projections: tuple[Projection, ...]
    low: Decimal
    high: Decimal
    """A 90% range for the total of the measured models, from resampling whole questions."""

    @property
    def cost(self) -> Decimal:
        return sum((row.cost for row in self.rows), Decimal(0))

    @property
    def hours(self) -> float:
        """At full concurrency throughout, without the setup time of each run."""
        busy = sum(row.seconds_per_run for row in self.rows) * self.size.runs
        return busy / self.size.concurrency / 3600


type Cell = tuple[str, StrategyId]


def build_forecast(
    records: Iterable[RunRecord],
    *,
    models: Mapping[str, ModelConfig],
    prices: PriceTable,
    size: Size,
    also: Sequence[str] = (),
    seed: int = 1,
) -> Forecast:
    cells: dict[Cell, list[RunRecord]] = defaultdict(list)
    for record in records:
        cells[record.key.model, record.key.strategy].append(record)
    order = list(models)
    if unknown := {model for model, _ in cells} - models.keys():
        raise LookupError(f"no model settings for {', '.join(sorted(unknown))}")
    ordered = sorted(cells, key=lambda cell: (order.index(cell[0]), cell[1]))
    rows = [_row(cell, cells[cell], prices.find(models[cell[0]]), size) for cell in ordered]
    low, high = _range(cells, {name: prices.find(models[name]) for name, _ in cells}, size, seed)
    measured = {model for model, _ in cells}
    return Forecast(
        size=size,
        rows=tuple(row for row in rows if row),
        projections=tuple(
            projection
            for name in also
            if name not in measured
            for cell in ordered
            if (projection := _project(models[name], prices, cell, cells[cell], size))
        ),
        low=low,
        high=high,
    )


def _finished(records: Iterable[RunRecord]) -> list[RunRecord]:
    return [r for r in records if r.outcome is not RunOutcome.INFRASTRUCTURE_ERROR]


def _run_cost(record: RunRecord, price: Price) -> Decimal:
    return sum((spend(usage, price) or Decimal(0) for usage in record.usage), Decimal(0))


def _row(cell: Cell, records: Sequence[RunRecord], price: Price, size: Size) -> Row | None:
    """Outages cost money too, so their spend is shared among the runs that finished."""
    finished = _finished(records)
    if not finished:
        return None
    each = sum((_run_cost(record, price) for record in records), Decimal(0)) / len(finished)
    # Refused requests are free. Lost or cut-off ones may have been billed.
    priced = [u for record in records for u in record.usage if not rejected(u)]
    plain = [uncached_equivalent(usage, price) for usage in priced]
    uncached = sum((cost for cost in plain if cost is not None), Decimal(0)) / len(finished)
    return Row(
        model=cell[0],
        strategy=cell[1],
        runs=len(finished),
        cost_per_run=each,
        cost=each * size.runs,
        uncached_cost=uncached * size.runs,
        seconds_per_run=mean((r.finished_at - r.started_at).total_seconds() for r in finished),
        unknown_costs=sum(spend(usage, price) is None for usage in priced),
        outages=len(records) - len(finished),
    )


def _range(
    cells: Mapping[Cell, Sequence[RunRecord]], prices: Mapping[str, Price], size: Size, seed: int
) -> tuple[Decimal, Decimal]:
    """Draws `size.questions` questions with replacement, the same ones for every cell."""
    totals: dict[str, dict[Cell, list[Decimal]]] = defaultdict(lambda: defaultdict(list))
    for cell, records in cells.items():
        for record in _finished(records):
            totals[record.key.case_id][cell].append(_run_cost(record, prices[cell[0]]))
    if not totals:
        return Decimal(0), Decimal(0)
    # A question's cost is the sum of each cell's mean, so a gap in one cell lowers it slightly.
    questions = [
        sum((sum(costs, Decimal(0)) / len(costs) for costs in by_cell.values()), Decimal(0))
        for by_cell in totals.values()
    ]
    rng = random.Random(seed)
    drawn = sorted(
        sum(rng.choices(questions, k=size.questions), Decimal(0)) * size.attempts
        for _ in range(_RESAMPLES)
    )
    return drawn[_RESAMPLES // 20], drawn[-_RESAMPLES // 20]


def _project(
    model: ModelConfig, prices: PriceTable, cell: Cell, records: Sequence[RunRecord], size: Size
) -> Projection | None:
    finished = _finished(records)
    price = prices.find(model)
    low = high = Decimal(0)
    long_context = requests = 0
    for record in finished:
        usages = [
            usage
            for usage in record.usage
            if input_tokens(usage) and usage.output_tokens is not None
        ]
        requests += len(usages)
        warm, cold = _cached(usages, model.route, price)
        low += sum((_known_cost(usage, price) for usage in warm), Decimal(0))
        high += sum((_known_cost(usage, price) for usage in cold), Decimal(0))
        if price.long_context:
            limit = price.long_context.above_input_tokens
            long_context += sum((input_tokens(usage) or 0) > limit for usage in usages)
    if not requests:
        return None
    scale = Decimal(size.runs) / len(finished)
    return Projection(
        model=model.key,
        source=cell[0],
        strategy=cell[1],
        low=low * scale,
        high=high * scale,
        long_context_requests=long_context,
        requests=requests,
    )


def _known_cost(usage: UsageRecord, price: Price) -> Decimal:
    cost = estimated_cost(usage, price)
    if cost is None:
        raise ValueError(f"no rate or token count to price a request to {price.model_id}")
    return cost


def _cached(
    usages: Sequence[UsageRecord], route: Route, price: Price
) -> tuple[list[UsageRecord], list[UsageRecord]]:
    """The same requests as a provider that caches the whole prompt each turn would count them.

    Each request reads what the one before it sent, and writes the rest. The first reads all of
    its input when warm and none when cold. The question is a small part of it, so warm is
    slightly too cheap. Without a rate for cache writes, new input is at the regular rate.
    """
    write = _WRITE_FIELD[route]
    if getattr(price.rates, write.removesuffix("_tokens")) is None:
        write = "uncached_input_tokens"

    def split(usage: UsageRecord, read: int) -> UsageRecord:
        total = input_tokens(usage) or 0
        counts = {
            "uncached_input_tokens": 0,
            "cache_read_tokens": min(read, total),
            "cache_write_5m_tokens": 0,
            "cache_write_30m_tokens": 0,
            "cache_write_1h_tokens": 0,
            "provider_cost": None,
            "provider_cost_currency": None,
        }
        counts[write] = max(total - read, 0)
        return usage.model_copy(update=counts)

    if not usages:
        return [], []
    later = [split(now, input_tokens(before) or 0) for before, now in pairwise(usages)]
    first = usages[0]
    return [split(first, input_tokens(first) or 0), *later], [split(first, 0), *later]


def render(forecast: Forecast) -> str:
    size = forecast.size
    lines = [
        f"Forecast for {size.questions} questions, {size.attempts} attempts each, "
        f"{size.concurrency} runs at a time.",
        "",
        "| Model | Strategy | Pilot runs | Cost per run | Cost | Cost without caching "
        "| Seconds per run |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in forecast.rows:
        at_least = "≥ " if row.unknown_costs else ""
        lines.append(
            f"| {row.model} | {row.strategy} | {row.runs} | {at_least}${row.cost_per_run:.4f} "
            f"| {at_least}${row.cost:.2f} | {at_least}${row.uncached_cost:.2f} "
            f"| {row.seconds_per_run:.0f} |"
        )
    duration = timedelta(minutes=round(forecast.hours * 60))
    unknown = sum(row.unknown_costs for row in forecast.rows)
    at_least = "≥ " if unknown else ""
    lines += [
        "",
        f"Total for these models: {at_least}${forecast.cost:.2f}, 90% range ${forecast.low:.2f} to "
        f"${forecast.high:.2f}. Time at full concurrency: {duration} (hours:minutes:seconds).",
        "The range covers only which questions were drawn. It says nothing about other changes, "
        "such as harder questions, price changes or a slower provider.",
    ]
    if unknown:
        lines.append(
            f"≥ marks a minimum. {unknown} model requests of unknown cost are left out, and out of "
            "the range too."
        )
    if outages := sum(row.outages for row in forecast.rows):
        lines.append(f"{outages} outages are left out of the run counts, but their cost is in.")
    if forecast.projections:
        lines += ["", *_projection_lines(forecast)]
    return "\n".join(lines) + "\n"


def _projection_lines(forecast: Forecast) -> list[str]:
    groups: dict[tuple[str, str], list[Projection]] = defaultdict(list)
    for item in forecast.projections:
        groups[item.model, item.source].append(item)
    lines = [
        "Models that have not run, priced on the tokens of one that has. A different model may "
        "take more or fewer steps, and count tokens differently, so treat these as rough.",
        "",
        "| Model | Tokens from | Strategy | Cost | Requests at long-context rates |",
        "|---|---|---|---:|---:|",
    ]
    for (model, source), items in groups.items():
        for item in items:
            lines.append(
                f"| {model} | {source} | {item.strategy} | ${item.low:.2f} to ${item.high:.2f} "
                f"| {item.long_context_requests} of {item.requests} |"
            )
        low = sum((item.low for item in items), Decimal(0))
        high = sum((item.high for item in items), Decimal(0))
        lines.append(f"| {model} | {source} | **All** | **${low:.2f} to ${high:.2f}** | |")
    return lines
