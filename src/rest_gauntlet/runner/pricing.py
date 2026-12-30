"""Cost estimates from measured usage and a dated price snapshot. Never an invoice."""

import tomllib
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from rest_gauntlet.contracts import ModelConfig, Route, UsageRecord
from rest_gauntlet.contracts._base import Contract

type Rate = Annotated[Decimal, Field(ge=0)]

_MILLION = Decimal(1_000_000)
_WRITES = ("cache_write_5m", "cache_write_30m", "cache_write_1h")
# Providers add a hidden tool-use prompt that is not in the request body.
_HIDDEN_INPUT_TOKENS = 2_000


class Rates(Contract):
    """Per million tokens. A cache write rate of None means the provider has no such charge."""

    input: Rate
    output: Rate
    cache_read: Rate
    cache_write_5m: Rate | None = None
    cache_write_30m: Rate | None = None
    cache_write_1h: Rate | None = None


class LongContext(Contract):
    """Rates for the whole request once its input, cached or not, passes the threshold."""

    above_input_tokens: int = Field(gt=0)
    rates: Rates


class Price(Contract):
    route: Route
    model_id: str
    upstream: str | None = None
    currency: Literal["USD"] = "USD"
    source: str = Field(min_length=1)
    checked: date
    rates: Rates
    """What is charged, so after any discount."""
    discount: Decimal = Field(default=Decimal(0), ge=0, lt=1)
    """An accepted discount, as a fraction. Preflight stops if the provider lists another."""
    long_context: LongContext | None = None
    max_input_tokens: int | None = Field(default=None, gt=0)
    """The provider rejects a longer request, unbilled, so none can cost more than this many."""

    def rates_for(self, input_tokens: int) -> Rates:
        if self.long_context and input_tokens > self.long_context.above_input_tokens:
            return self.long_context.rates
        return self.rates


class PriceTable(Contract):
    price: tuple[Price, ...]

    @classmethod
    def load(cls, path: Path) -> PriceTable:
        text = path.read_text(encoding="utf-8")
        return cls.model_validate(tomllib.loads(text, parse_float=Decimal))

    def find(self, model: ModelConfig) -> Price:
        wanted = (model.route, model.model_id, model.upstream)
        found = [p for p in self.price if (p.route, p.model_id, p.upstream) == wanted]
        if len(found) != 1:
            raise LookupError(f"{model.key}: need exactly one price, found {len(found)}")
        return found[0]


def _input_parts(usage: UsageRecord, rates: Rates) -> list[tuple[int, Decimal]] | None:
    """Each input count with its rate, or None if a billable count is unknown."""
    parts: list[tuple[int | None, Decimal | None]] = [
        (usage.uncached_input_tokens, rates.input),
        (usage.cache_read_tokens, rates.cache_read),
        *((getattr(usage, f"{name}_tokens"), getattr(rates, name)) for name in _WRITES),
    ]
    known = []
    for tokens, rate in parts:
        if rate is None and not tokens:
            continue
        if tokens is None or rate is None:
            return None
        known.append((tokens, rate))
    return known


def _costs(usage: UsageRecord, price: Price) -> tuple[Decimal, Decimal] | None:
    counts = _input_parts(usage, price.rates)
    if counts is None or usage.output_tokens is None:
        return None
    total = sum(tokens for tokens, _ in counts)
    rates = price.rates_for(total)
    parts = _input_parts(usage, rates)
    if parts is None:
        return None
    output = usage.output_tokens * rates.output
    actual = sum((tokens * rate for tokens, rate in parts), output)
    return actual / _MILLION, (total * rates.input + output) / _MILLION


def estimated_cost(usage: UsageRecord, price: Price) -> Decimal | None:
    """Measured tokens at the rates that apply to each. None if any billable count is unknown."""
    costs = _costs(usage, price)
    return costs and costs[0]


def uncached_equivalent(usage: UsageRecord, price: Price) -> Decimal | None:
    """The same request with every input token at the regular input rate."""
    costs = _costs(usage, price)
    return costs and costs[1]


def cost_bound(usage: UsageRecord, price: Price) -> Decimal | None:
    """An upper bound for spending when the provider left out how much input it cached."""
    if usage.uncached_input_tokens is None or usage.output_tokens is None:
        return None
    counts = (usage.uncached_input_tokens, usage.cache_read_tokens)
    writes = (getattr(usage, f"{name}_tokens") for name in _WRITES)
    tokens = sum(count or 0 for count in (*counts, *writes))
    return _at_dearest(price, tokens, usage.output_tokens)


def worst_case(
    price: Price, *, body_bytes: int, max_tokens: int, counted_tokens: int = 0
) -> Decimal:
    """An upper bound before sending: no more tokens than bytes, at the dearest input rate.

    `counted_tokens` is for text that the provider has counted, and `body_bytes` leaves that out.
    """
    tokens = counted_tokens + body_bytes + _HIDDEN_INPUT_TOKENS
    if price.max_input_tokens is not None:
        tokens = min(tokens, price.max_input_tokens)
    return _at_dearest(price, tokens, max_tokens)


def _at_dearest(price: Price, input_tokens: int, output_tokens: int) -> Decimal:
    rates = price.rates_for(input_tokens)
    dearest = max(rates.input, rates.cache_read, *(getattr(rates, n) or 0 for n in _WRITES))
    return (input_tokens * dearest + output_tokens * rates.output) / _MILLION
