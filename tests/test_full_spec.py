"""Strategy A, through the real run loop with the real reduced specification."""

import hashlib
from decimal import Decimal

from runner.helpers import (
    ANTHROPIC_TEXT,
    ANTHROPIC_TOOL,
    CASE,
    HAIKU,
    KEYS,
    LIMITS,
    PRICES,
    Provider,
    anthropic_reply,
)

from rest_gauntlet.contracts import RunOutcome, StrategyId
from rest_gauntlet.runner import BenchmarkRunLoop, ProviderModels, SpendLedger
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.full_spec import INTRODUCTION, FullSpecStrategy
from rest_gauntlet.stubs import stub_gateway_factory

SPEC = load_reduced_spec()
USAGE = {"input_tokens": 100, "output_tokens": 50}


async def test_the_model_gets_the_whole_spec_first_and_one_tool() -> None:
    replies = [anthropic_reply(block, usage=USAGE) for block in (ANTHROPIC_TOOL, ANTHROPIC_TEXT)]
    provider = Provider(*replies, *replies)
    async with ProviderModels(transport=provider.transport, environ=KEYS) as models:
        loop = BenchmarkRunLoop(
            models=models,
            gateways=stub_gateway_factory(LIMITS),
            spec=SPEC,
            limits=LIMITS,
            prices=PRICES,
            ledger=SpendLedger(Decimal(10)),
        )
        records = [
            await loop.run(case=CASE, strategy=FullSpecStrategy(), model=HAIKU, attempt=attempt)
            for attempt in (1, 2)
        ]

    for record in records:
        assert record.outcome is RunOutcome.COMPLETED
        assert record.key.strategy is StrategyId.A
        assert [call.name for call in record.tool_calls] == ["api_get"]
        assert [event.path for event in record.gateway_events] == ["/api/stock/"]

    bodies = provider.bodies
    assert len(bodies) == 4
    # Prompt caching needs the same tools and instructions in every request of every run.
    assert all(body["system"] == bodies[0]["system"] for body in bodies)
    assert all(body["tools"] == bodies[0]["tools"] for body in bodies)
    assert [tool["name"] for tool in bodies[0]["tools"]] == ["api_get"]
    (block,) = bodies[0]["system"]
    assert block["cache_control"]["type"] == "ephemeral"
    assert block["text"].startswith(INTRODUCTION)
    document = block["text"].removeprefix(INTRODUCTION)
    assert hashlib.sha256(document.encode()).hexdigest() == SPEC.sha256
    assert CASE.question not in block["text"]
