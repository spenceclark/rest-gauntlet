from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from rest_gauntlet.benchmark.forecast import Forecast, Size, build_forecast, render
from rest_gauntlet.benchmark.setup import ROOT, load_models
from rest_gauntlet.contracts import (
    Answered,
    RunKey,
    RunOutcome,
    RunRecord,
    StrategyId,
    UsageRecord,
)
from rest_gauntlet.runner import PriceTable

MODELS = load_models(ROOT / "config/models.toml")
PRICES = PriceTable.load(ROOT / "config/prices.toml")
QWEN, HAIKU, MISTRAL = "qwen4-35b", "haiku-5.5", "mistral-5-flash"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
SIZE = Size(questions=40, attempts=3, concurrency=4)


def usage(
    total: int, read: int = 0, cost: str | None = "0.01", output: int | None = 100
) -> UsageRecord:
    return UsageRecord(
        route="openrouter",
        model_id="x",
        started_at=NOW,
        finished_at=NOW,
        uncached_input_tokens=total - read,
        cache_read_tokens=read,
        cache_write_5m_tokens=0,
        output_tokens=output,
        provider_cost=None if cost is None else Decimal(cost),
        provider_cost_currency=None if cost is None else "USD",
    )


def record(case: str, *usages: UsageRecord, seconds: int = 60, outage: bool = False) -> RunRecord:
    return RunRecord(
        record_id=f"{case}-{outage}",
        key=RunKey(case_id=case, strategy=StrategyId.A, model=QWEN, attempt=1),
        started_at=NOW,
        finished_at=NOW + timedelta(seconds=seconds),
        outcome=RunOutcome.INFRASTRUCTURE_ERROR if outage else RunOutcome.COMPLETED,
        answer=None if outage else Answered(value=1),
        usage=usages,
        limits_sha256="x",
        spec_sha256="x",
    )


def forecast(*records: RunRecord, also: tuple[str, ...] = ()) -> Forecast:
    return build_forecast(records, models=MODELS, prices=PRICES, size=SIZE, also=also)


def test_cost_scales_by_run_and_outages_add_cost_but_not_runs() -> None:
    found = forecast(
        record("a", usage(1000, cost="0.01")),
        record("b", usage(1000, cost="0.02"), usage(1000, cost="0.02"), seconds=120),
        record("c", usage(1000, cost="0.01"), seconds=999, outage=True),
    )
    (row,) = found.rows
    assert (row.runs, row.outages) == (2, 1)
    assert row.cost_per_run == Decimal("0.03")
    assert row.cost == found.cost == Decimal("3.60")
    assert row.seconds_per_run == 90
    assert found.hours == 90 * 120 / 4 / 3600
    assert Decimal("1.2") <= found.low < Decimal("3") < found.high <= Decimal("4.8")
    assert "1 outages are left out" in render(found)


def test_unknown_costs_are_marked_as_a_minimum() -> None:
    found = forecast(record("a", usage(1000), usage(1000, cost=None, output=None)))
    assert found.rows[0].unknown_costs == 1
    assert "≥ $0.0100" in render(found)


@pytest.mark.parametrize("outage", [False, True])
@pytest.mark.parametrize("error", ["ReadError: reset", "HTTP 200, response not read. ReadError: x"])
def test_a_lost_request_makes_the_total_a_minimum_but_a_refused_one_is_free(
    error: str, outage: bool
) -> None:
    def failed(error: str) -> UsageRecord:
        return UsageRecord(
            route="openrouter", model_id="x", started_at=NOW, finished_at=NOW, error=error
        )

    good = record("a", failed("HTTP 503: busy"), usage(1000))
    found = forecast(good)
    assert found.rows[0].unknown_costs == 0
    assert "≥" not in render(found)

    lost = record("b", failed(error), *(() if outage else (usage(1000),)), outage=outage)
    found = forecast(good, lost)
    assert found.rows[0].unknown_costs == 1
    assert "Total for these models: ≥ $" in render(found)
    assert "1 model requests of unknown cost" in render(found)


def test_an_unrun_model_is_priced_on_the_measured_tokens() -> None:
    found = forecast(record("a", usage(50_000), usage(120_000, read=50_000)), also=(HAIKU,))
    (item,) = found.projections
    # Haiku: 0.10 in, 0.50 out, 0.01 read, 0.125 written, and five times that above 100,000.
    output = 100 * Decimal("0.5")
    second = 5 * (50_000 * Decimal("0.01") + 70_000 * Decimal("0.125") + output)
    assert item.low == (50_000 * Decimal("0.01") + output + second) / 1_000_000 * 120
    assert item.high == (50_000 * Decimal("0.125") + output + second) / 1_000_000 * 120
    assert (item.long_context_requests, item.requests) == (1, 2)
    assert "| 1 of 2 |" in render(found)


def test_new_input_costs_the_regular_rate_where_there_is_no_cache_write_rate() -> None:
    found = forecast(record("a", usage(1000), usage(3000), usage(9, output=None)), also=(MISTRAL,))
    (item,) = found.projections
    # Mistral: 0.105 in, 0.30 out, 0.0125 read.
    second = 1000 * Decimal("0.0125") + 2000 * Decimal("0.105")
    output = 200 * Decimal("0.30")
    assert item.low == (1000 * Decimal("0.0125") + second + output) / 1_000_000 * 120
    assert item.high == (1000 * Decimal("0.105") + second + output) / 1_000_000 * 120
    assert item.requests == 2


def test_a_model_that_ran_is_not_projected_and_an_unknown_one_is_refused() -> None:
    assert forecast(record("a", usage(1000)), also=(QWEN,)).projections == ()
    with pytest.raises(LookupError, match=QWEN):
        build_forecast([record("a", usage(1000))], models={}, prices=PRICES, size=SIZE)
