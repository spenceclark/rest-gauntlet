from datetime import UTC, datetime
from decimal import Decimal

import pytest

from rest_gauntlet.contracts import Family, Route, UsageRecord
from rest_gauntlet.runner import estimated_cost, uncached_equivalent
from rest_gauntlet.runner.pricing import worst_case
from rest_gauntlet.runner.usage import map_usage

from .helpers import DEEPSEEK, HAIKU, LUNA, PRICES

NOW = datetime(2026, 1, 1, tzinfo=UTC)
PRICE = PRICES.find(HAIKU)


def usage(**counts: int | None) -> UsageRecord:
    known: dict[str, int | None] = {
        "uncached_input_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_5m_tokens": 0,
        "cache_write_1h_tokens": 0,
        "output_tokens": 0,
    }
    return UsageRecord.model_validate(
        {"route": "anthropic", "model_id": "m", "started_at": NOW, "finished_at": NOW}
        | known
        | counts
    )


def test_long_context_rates_apply_to_the_whole_request_including_cached_input() -> None:
    at = usage(uncached_input_tokens=1000, cache_read_tokens=99_000, output_tokens=1000)
    assert estimated_cost(at, PRICE) == Decimal("0.00159")
    over = usage(uncached_input_tokens=1001, cache_read_tokens=99_000, output_tokens=1000)
    assert estimated_cost(over, PRICE) == Decimal("0.0079505")
    assert uncached_equivalent(over, PRICE) == Decimal("0.0525005")


def test_write_lifetimes_have_their_own_rates() -> None:
    both = usage(cache_write_5m_tokens=1000, cache_write_1h_tokens=1000)
    assert estimated_cost(both, PRICE) == Decimal("0.000325")


@pytest.mark.parametrize(
    "missing",
    ["uncached_input_tokens", "cache_read_tokens", "cache_write_5m_tokens", "output_tokens"],
)
def test_an_unknown_count_makes_the_cost_unknown(missing: str) -> None:
    assert estimated_cost(usage(**{missing: None}), PRICE) is None
    assert uncached_equivalent(usage(**{missing: None}), PRICE) is None


def test_a_write_without_a_rate_makes_the_cost_unknown() -> None:
    assert estimated_cost(usage(cache_write_30m_tokens=1), PRICE) is None


def test_worst_case_covers_the_dearest_split() -> None:
    bound = worst_case(PRICE, body_bytes=50_000, max_tokens=1000)
    dearest = usage(cache_write_1h_tokens=50_000, output_tokens=1000)
    cost = estimated_cost(dearest, PRICE)
    assert cost is not None
    assert bound >= cost


def test_missing_or_duplicate_prices_are_errors() -> None:
    with pytest.raises(LookupError):
        PRICES.find(LUNA.model_copy(update={"model_id": "other"}))
    with pytest.raises(LookupError):
        PRICES.find(DEEPSEEK.model_copy(update={"upstream": "other"}))


def test_inconsistent_provider_counts_become_unknown() -> None:
    counts = map_usage(
        Route.OPENROUTER,
        Family.MISTRAL,
        {
            "prompt_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 20, "cache_write_tokens": 5},
            "completion_tokens": 1,
            "completion_tokens_details": {"reasoning_tokens": 2},
        },
    )
    assert counts == {
        "uncached_input_tokens": None,
        "cache_read_tokens": 20,
        # OpenRouter gives no lifetime, and only Qwen's is documented.
        "cache_write_5m_tokens": None,
        "output_tokens": 1,
        "reasoning_tokens": None,
    }
    assert set(map_usage(Route.OPENAI, Family.GPT, {}).values()) == {None}


def test_a_12_hour_openai_write_is_never_priced_as_30_minutes() -> None:
    details = {
        "cached_tokens": 0,
        "cache_write_tokens": 7,
        "cache_write_tokens_details": {"ttl_30m_tokens": 3, "ttl_12h_tokens": 4},
    }
    counts = map_usage(
        Route.OPENAI, Family.GPT, {"input_tokens": 9, "input_tokens_details": details}
    )
    assert (counts["uncached_input_tokens"], counts["cache_write_30m_tokens"]) == (None, None)
