"""The gate G2 checks: free ones against OpenRouter's own listing, then one paid run per pair.

Each pair of model and strategy answers one easy question. Its record shows whether the provider
accepted the prompt and tools, a tool ran, the final answer parsed, and the usage and cost were
what our price file expects. Whether the answer is right is not checked here.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx2

from rest_gauntlet.contracts import (
    Limits,
    ModelConfig,
    Route,
    RunOutcome,
    RunRecord,
    StrategyId,
    UsageRecord,
)
from rest_gauntlet.runner import Price, PriceTable, estimated_cost
from rest_gauntlet.runner.providers import BASE_URLS
from rest_gauntlet.runner.spend import append_jsonl

# Strategy A's first request, rounded up. The spec is at most 96,205 tokens by the public tokenizers.
# Tool results are JSON, at about 3 characters a token.
_LARGEST_PREFIX_TOKENS = 100_000
_CHARS_PER_TOKEN = 3
# OpenRouter rounds what it reports.
_COST_TOLERANCE = Decimal("0.000001")

_RATES = {
    "prompt": "input",
    "completion": "output",
    "input_cache_read": "cache_read",
    "input_cache_write": "cache_write_5m",
}
# Settings whose name in our config differs from the parameter's name at OpenRouter.
_PARAMETERS = {"openrouter_reasoning": "reasoning", "thinking": "reasoning"}


class SavingTransport(httpx2.AsyncBaseTransport):
    """Appends each response body to a file, to compare with the samples our tests use.

    Requests and headers are not kept, so no key can end up in the file.
    """

    def __init__(self, path: Path, inner: httpx2.AsyncBaseTransport | None = None) -> None:
        self._path = path
        self._inner = inner or httpx2.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self._inner.handle_async_request(request)
        text = (await response.aread()).decode("utf-8", errors="replace")
        entry = {"host": request.url.host, "status": response.status_code, "body": text}
        append_jsonl(self._path, entry)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


@dataclass(frozen=True)
class Endpoint:
    """One upstream of an OpenRouter model, and what is wrong with it for this benchmark."""

    provider_name: str | None
    problems: tuple[str, ...]


def fetch_endpoints(model_id: str) -> list[dict[str, Any]]:
    """Public and free. Sends no key."""
    response = httpx2.get(
        f"{BASE_URLS[Route.OPENROUTER]}/models/{model_id}/endpoints", timeout=30
    ).raise_for_status()
    endpoints = response.json()["data"]["endpoints"]
    assert isinstance(endpoints, list)
    return endpoints


def check_endpoint(
    model: ModelConfig, price: Price, limits: Limits, endpoints: Sequence[Mapping[str, Any]]
) -> Endpoint:
    assert model.upstream is not None
    # A shorter tag also matches every region and tier below it.
    covered = [
        e
        for e in endpoints
        if e["tag"] == model.upstream or e["tag"].startswith(f"{model.upstream}/")
    ]
    if len(covered) != 1:
        tags = ", ".join(e["tag"] for e in covered) or "nothing"
        return Endpoint(None, (f"upstream {model.upstream} must match one endpoint, not {tags}",))
    (endpoint,) = covered
    problems = _price_problems(price, endpoint["pricing"])
    supported = set(endpoint["supported_parameters"])
    wanted = {"tools", "max_tokens"} | {
        _PARAMETERS.get(name, name)
        for name in model.settings
        if name in _PARAMETERS or not name.startswith("openrouter_")
    }
    problems += [f"does not support {name}" for name in sorted(wanted - supported)]
    max_tokens = model.settings["max_tokens"]
    assert isinstance(max_tokens, int)
    most = endpoint.get("max_completion_tokens")
    if most is not None and most < max_tokens:
        problems.append(f"allows {most} output tokens, fewer than max_tokens")
    needed = (
        _LARGEST_PREFIX_TOKENS
        + limits.tool_calls * limits.response_chars // _CHARS_PER_TOKEN
        + max_tokens
    )
    if endpoint["context_length"] < needed:
        problems.append(f"context is {endpoint['context_length']}, a full run may need {needed}")
    return Endpoint(endpoint["provider_name"], tuple(problems))


def _price_problems(price: Price, pricing: Mapping[str, Any]) -> list[str]:
    problems = []
    for theirs, ours in _RATES.items():
        listed = pricing.get(theirs)
        listed = None if listed is None else Decimal(str(listed)) * 1_000_000
        if listed != (saved := getattr(price.rates, ours)):
            problems.append(f"price of {ours} is {listed}, but prices.toml says {saved}")
    discount = Decimal(str(pricing.get("discount") or 0))
    if discount != price.discount:
        problems.append(f"discount is {discount}, but prices.toml says {price.discount}")
    if pricing.get("overrides") and not price.long_context:
        problems.append("the price changes with the time or prompt size")
    return problems


class Support(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    """The provider refused the request itself. Report it, do not work around it."""
    FAILED = "failed"
    """It ran, but something needs a look before a pilot."""
    INCONCLUSIVE = "inconclusive"
    """An outage, or not run."""


@dataclass(frozen=True)
class Pair:
    model: str
    strategy: StrategyId
    support: Support
    problems: tuple[str, ...]
    first_input_tokens: int | None
    requests: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost: Decimal


def check_pair(
    model: ModelConfig,
    strategy: StrategyId,
    record: RunRecord | None,
    prices: PriceTable,
    provider_name: str | None,
) -> Pair:
    if record is None:
        nothing = ("not run",)
        return Pair(model.key, strategy, Support.INCONCLUSIVE, nothing, None, 0, 0, 0, Decimal(0))
    price = prices.find(model)
    problems: list[str] = []
    support = Support.SUPPORTED
    if record.outcome is not RunOutcome.COMPLETED:
        problems.append(f"{record.outcome}: {record.error}")
        refused = bool(record.usage) and record.usage[-1].error is not None
        if record.outcome is RunOutcome.INFRASTRUCTURE_ERROR:
            support = Support.INCONCLUSIVE
        elif record.outcome is RunOutcome.MODEL_ERROR and refused:
            support = Support.UNSUPPORTED
    if not any(call.result is not None and not call.failed for call in record.tool_calls):
        problems.append("no tool call succeeded")
    for number, usage in enumerate(record.usage, 1):
        if usage.error is None:
            problems += [
                f"request {number}: {problem}"
                for problem in usage_problems(usage, price, provider_name)
            ]
    if problems and support is Support.SUPPORTED:
        support = Support.FAILED
    return Pair(
        model=model.key,
        strategy=strategy,
        support=support,
        problems=tuple(problems),
        first_input_tokens=input_tokens(record.usage[0]) if record.usage else None,
        requests=len(record.usage),
        cache_read_tokens=sum(usage.cache_read_tokens or 0 for usage in record.usage),
        cache_write_tokens=sum(_writes(usage) for usage in record.usage),
        cost=sum((spend(usage, price) or Decimal(0) for usage in record.usage), Decimal(0)),
    )


def usage_problems(usage: UsageRecord, price: Price, provider_name: str | None) -> list[str]:
    """Where a real response differs from what usage.py and prices.toml expect."""
    problems = []
    if provider_name is not None and usage.upstream != provider_name:
        problems.append(f"served by {usage.upstream}, not {provider_name}")
    counted = input_tokens(usage)
    if counted is None or usage.output_tokens is None:
        problems.append("token counts are missing")
    total = usage.native.get("prompt_tokens", usage.native.get("input_tokens"))
    # Anthropic's input_tokens leaves cached input out, so there is no total to compare.
    if usage.route != Route.ANTHROPIC and counted != total:
        problems.append(f"input counts add up to {counted}, but the provider says {total}")
    estimate = estimated_cost(usage, price)
    if estimate is None:
        problems.append("the cost cannot be estimated")
    elif usage.provider_cost is not None and abs(estimate - usage.provider_cost) > _COST_TOLERANCE:
        problems.append(f"estimated ${estimate}, but the provider charged ${usage.provider_cost}")
    return problems


def _writes(usage: UsageRecord) -> int:
    return (
        (usage.cache_write_5m_tokens or 0)
        + (usage.cache_write_30m_tokens or 0)
        + (usage.cache_write_1h_tokens or 0)
    )


def input_tokens(usage: UsageRecord) -> int | None:
    """Every input token, cached or not."""
    if usage.uncached_input_tokens is None:
        return None
    return usage.uncached_input_tokens + (usage.cache_read_tokens or 0) + _writes(usage)


def spend(usage: UsageRecord, price: Price) -> Decimal | None:
    """The provider's own figure where there is one, otherwise the estimate."""
    return estimated_cost(usage, price) if usage.provider_cost is None else usage.provider_cost


def pair_table(pairs: Iterable[Pair]) -> str:
    lines = [
        "| Model | Strategy | Result | First request, input tokens | Requests "
        "| Cache reads | Cache writes | Cost |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    notes = []
    for pair in pairs:
        first = "unknown" if pair.first_input_tokens is None else f"{pair.first_input_tokens:,}"
        lines.append(
            f"| {pair.model} | {pair.strategy} | {pair.support} | {first} | {pair.requests} "
            f"| {pair.cache_read_tokens:,} | {pair.cache_write_tokens:,} | ${pair.cost:.5f} |"
        )
        notes += [f"- {pair.model} {pair.strategy}: {problem}" for problem in pair.problems]
    return "\n".join([*lines, *(["", *notes] if notes else [])])


def pairs_json(pairs: Iterable[Pair]) -> str:
    return json.dumps([vars(pair) for pair in pairs], default=str, indent=2) + "\n"
