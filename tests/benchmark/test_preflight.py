"""Uses responses captured by the paid preflight of 28 December 2026: strategy A's two requests
for each model. The generation IDs were replaced, and nothing else."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from runner.helpers import CASE, KEYS, LIMITS, Provider

from rest_gauntlet.benchmark.preflight import (
    Pair,
    SavingTransport,
    Support,
    check_endpoint,
    check_pair,
    pair_table,
)
from rest_gauntlet.benchmark.setup import ROOT, load_models
from rest_gauntlet.contracts import AnswerKind, RunRecord, ScalarSpec, StrategyId
from rest_gauntlet.runner import BenchmarkRunLoop, PriceTable, ProviderModels, SpendLedger
from rest_gauntlet.stubs import StubStrategy, stub_gateway_factory, stub_spec

MODELS = load_models(ROOT / "config/models.toml")
PRICES = PriceTable.load(ROOT / "config/prices.toml")
REAL = json.loads((ROOT / "tests/data/openrouter-responses.json").read_bytes())
NAMES = {"deepseek-v4.1-flash": "DeepInfra", "qwen4-35b": "Alibaba"}
QUESTION = CASE.model_copy(update={"answer_format": ScalarSpec(kind=AnswerKind.STRING)})


async def replay(key: str, *replies: httpx2.Response, saved: Path) -> RunRecord:
    transport = SavingTransport(saved, Provider(*replies).transport)
    async with ProviderModels(transport=transport, environ=KEYS) as models:
        loop = BenchmarkRunLoop(
            models=models,
            gateways=stub_gateway_factory(LIMITS),
            spec=stub_spec(),
            limits=LIMITS,
            prices=PRICES,
            ledger=SpendLedger(Decimal(1)),
        )
        return await loop.run(case=QUESTION, strategy=StubStrategy(), model=MODELS[key], attempt=1)


def real(key: str) -> list[httpx2.Response]:
    return [httpx2.Response(200, json=body) for body in REAL[MODELS[key].model_id]]


def check(key: str, record: RunRecord | None, prices: PriceTable = PRICES) -> Pair:
    return check_pair(MODELS[key], StrategyId.A, record, prices, NAMES[key])


@pytest.mark.parametrize(
    ("key", "first", "reads", "writes"),
    [("deepseek-v4.1-flash", 59_527, 119_424, 0), ("qwen4-35b", 54_871, 54_865, 55_283)],
)
async def test_real_responses_match_our_usage_mapping_and_prices(
    key: str, first: int, reads: int, writes: int, tmp_path: Path
) -> None:
    record = await replay(key, *real(key), saved=tmp_path / "saved.jsonl")
    pair = check(key, record)
    assert (pair.support, pair.problems) == (Support.SUPPORTED, ())
    assert (pair.first_input_tokens, pair.cache_read_tokens) == (first, reads)
    assert (pair.cache_write_tokens, pair.requests) == (writes, 2)
    saved = [json.loads(line) for line in (tmp_path / "saved.jsonl").read_text().splitlines()]
    assert [json.loads(entry["body"]) for entry in saved] == REAL[MODELS[key].model_id]
    assert "sk-test" not in (tmp_path / "saved.jsonl").read_text()


async def test_differences_from_the_price_file_or_upstream_are_reported(tmp_path: Path) -> None:
    key = "qwen4-35b"
    record = await replay(key, *real(key), saved=tmp_path / "saved.jsonl")
    dearer = PriceTable(
        price=tuple(
            p.model_copy(update={"rates": p.rates.model_copy(update={"input": Decimal(9)})})
            for p in PRICES.price
        )
    )
    problems = check(key, record, dearer).problems
    assert any("the provider charged" in problem for problem in problems)
    other = check_pair(MODELS[key], StrategyId.A, record, PRICES, "Someone")
    assert other.support is Support.FAILED
    assert "request 1: served by Alibaba, not Someone" in other.problems


@pytest.mark.parametrize(
    ("status", "support"), [(400, Support.UNSUPPORTED), (401, Support.INCONCLUSIVE)]
)
async def test_a_refusal_is_unsupported_and_an_outage_is_inconclusive(
    status: int, support: Support, tmp_path: Path
) -> None:
    refusal = httpx2.Response(status, json={"error": {"message": "too many tools"}})
    record = await replay("qwen4-35b", refusal, saved=tmp_path / "saved.jsonl")
    pair = check("qwen4-35b", record)
    assert pair.support is support
    assert "too many tools" in pair_table([pair])
    assert check("qwen4-35b", None).support is Support.INCONCLUSIVE


def endpoint(**changes: Any) -> dict[str, Any]:
    """Alibaba's entry for Qwen as OpenRouter listed it, without the fields we do not read."""
    return {
        "tag": "alibaba",
        "provider_name": "Alibaba",
        "context_length": 1_000_000,
        "max_completion_tokens": 131_072,
        "supported_parameters": ["max_tokens", "tools", "tool_choice", "reasoning"],
        "pricing": {
            "prompt": "0.00000006",
            "completion": "0.00000036",
            "input_cache_read": "0.000000003",
            "input_cache_write": "0.000000075",
            "discount": 0,
        },
        **changes,
    }


def listing(*endpoints: dict[str, Any]) -> tuple[str, ...]:
    model = MODELS["qwen4-35b"]
    return check_endpoint(model, PRICES.find(model), LIMITS, endpoints).problems


def test_a_matching_endpoint_has_no_problems() -> None:
    assert listing(endpoint(), endpoint(tag="alibaba-other")) == ()


def test_an_accepted_discount_must_still_be_listed() -> None:
    model = MODELS["qwen4-35b"]
    price = PRICES.find(model).model_copy(update={"discount": Decimal("0.5")})
    pricing = endpoint()["pricing"]
    offer = endpoint(pricing={**pricing, "discount": 0.5})
    assert check_endpoint(model, price, LIMITS, [offer]).problems == ()
    (ended,) = check_endpoint(model, price, LIMITS, [endpoint()]).problems
    assert "discount is 0" in ended


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"context_length": 262_144}, "context is 262144"),
        ({"max_completion_tokens": 8_000}, "allows 8000 output tokens"),
        ({"supported_parameters": ["max_tokens"]}, "does not support tools"),
        ({"pricing": {**endpoint()["pricing"], "prompt": "0.0000001"}}, "price of input is"),
        ({"pricing": {**endpoint()["pricing"], "discount": 0.5}}, "discount is 0.5"),
        ({"pricing": {**endpoint()["pricing"], "overrides": [{}]}}, "changes with the time"),
    ],
)
def test_an_unsuitable_endpoint_is_explained(changes: dict[str, Any], problem: str) -> None:
    (found,) = listing(endpoint(**changes))
    assert problem in found


def test_a_pin_that_covers_several_regions_or_none_is_refused() -> None:
    assert "alibaba, alibaba/us-east-1" in listing(endpoint(), endpoint(tag="alibaba/us-east-1"))[0]
    assert "not nothing" in listing(endpoint(tag="other"))[0]
