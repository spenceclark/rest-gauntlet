"""Provider responses in each provider's documented shape. They are written from the public API
docs, not captured from live calls, which need approval. Gate G2 should compare them with real
responses."""

import json
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.models import Model

from rest_gauntlet.contracts import (
    AnswerKind,
    Case,
    Category,
    Family,
    Limits,
    ModelConfig,
    Route,
    RunRecord,
    ScalarSpec,
    Split,
    Strategy,
)
from rest_gauntlet.runner import (
    BenchmarkRunLoop,
    ModelFactory,
    PriceTable,
    ProviderModels,
    SpendLedger,
)
from rest_gauntlet.runner.pricing import Price, Rates
from rest_gauntlet.runner.recorder import RunRecorder
from rest_gauntlet.stubs import (
    STUB_MODEL,
    StubStrategy,
    scripted_model,
    stub_gateway_factory,
    stub_spec,
)

ROOT = Path(__file__).parents[2]
LIMITS = Limits.load(ROOT / "config/limits.toml")
KEYS = {route.api_key_env: f"sk-test-{route}" for route in Route}
GOOD = '{"status": "answered", "value": 12}'
STOCK_ARGS = {"path": "/api/stock/", "query": {"part": 1, "limit": 10}}
STOCK = ToolCallPart("api_get", STOCK_ARGS)
CASE = Case(
    id="stub-001",
    split=Split.DEV,
    category=Category.AGGREGATION,
    template_id="stub",
    question="How many units of part W-1 are physically in stock?",
    answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
)

HAIKU = ModelConfig(
    key="haiku",
    family=Family.CLAUDE,
    route=Route.ANTHROPIC,
    model_id="claude-haiku-5-5",
    settings={"max_tokens": 4000},
)
LUNA = ModelConfig(
    key="luna",
    family=Family.GPT,
    route=Route.OPENAI,
    model_id="gpt-6-luna",
    settings={"max_tokens": 4000},
)
DEEPSEEK = ModelConfig(
    key="deepseek",
    family=Family.DEEPSEEK,
    route=Route.OPENROUTER,
    model_id="deepseek/deepseek-test",
    upstream="deepseek",
    settings={"max_tokens": 4000},
)
QWEN = ModelConfig(
    key="qwen",
    family=Family.QWEN,
    route=Route.OPENROUTER,
    model_id="qwen/qwen3.6-plus",
    upstream="alibaba",
    settings={"max_tokens": 4000},
)

# Made-up rates for the OpenRouter models, whose real ones wait for the upstream choice.
PRICES = PriceTable(
    price=(
        *PriceTable.load(ROOT / "config/prices.toml").price,
        *(
            Price(
                route=m.route,
                model_id=m.model_id,
                upstream=m.upstream,
                source="test",
                checked=date(2026, 1, 1),
                rates=Rates(
                    input=Decimal("0.4"),
                    output=Decimal("2"),
                    cache_read=Decimal("0.04"),
                    cache_write_5m=Decimal("0.5") if m is QWEN else None,
                ),
            )
            for m in (DEEPSEEK, QWEN)
        ),
    )
)


def anthropic_reply(*content: dict[str, Any], usage: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(
        200,
        headers={"request-id": "req_1"},
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-haiku-5-5",
            "content": list(content),
            "stop_reason": "tool_use" if content[-1]["type"] == "tool_use" else "end_turn",
            "stop_sequence": None,
            "usage": usage,
        },
    )


def openai_reply(*items: dict[str, Any], usage: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(
        200,
        headers={"x-request-id": "req_1"},
        json={
            "id": "resp_1",
            "object": "response",
            "created_at": 1,
            "status": "completed",
            "error": None,
            "incomplete_details": None,
            "model": "gpt-6-luna-2026-10-01",
            "output": list(items),
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "usage": usage,
        },
    )


def openrouter_reply(message: dict[str, Any], usage: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "gen-1",
            "object": "chat.completion",
            "created": 1,
            "provider": "Alibaba",
            "model": "qwen/qwen3.6-plus-04-02",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                    "native_finish_reason": "stop",
                    "message": {"role": "assistant", "content": None, **message},
                }
            ],
            "usage": usage,
        },
    )


ANTHROPIC_TOOL = {"type": "tool_use", "id": "toolu_1", "name": "api_get", "input": STOCK_ARGS}
ANTHROPIC_TEXT = {"type": "text", "text": GOOD}
OPENAI_TOOL = {
    "type": "function_call",
    "id": "fc_1",
    "call_id": "call_1",
    "name": "api_get",
    "arguments": json.dumps(STOCK_ARGS),
    "status": "completed",
}
OPENAI_TEXT = {
    "type": "message",
    "id": "msg_1",
    "role": "assistant",
    "status": "completed",
    "content": [{"type": "output_text", "text": GOOD, "annotations": []}],
}
CHAT_TOOL = {
    "tool_calls": [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "api_get", "arguments": json.dumps(STOCK_ARGS)},
        }
    ]
}
CHAT_TEXT = {"content": GOOD}


class Provider:
    """Replays responses in order, repeating the last, and keeps the requests it got."""

    def __init__(self, *replies: httpx2.Response | Callable[[], httpx2.Response]) -> None:
        self._replies = replies
        self.requests: list[httpx2.Request] = []

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(request.content) for request in self.requests]

    @property
    def transport(self) -> httpx2.MockTransport:
        def handle(request: httpx2.Request) -> httpx2.Response:
            reply = self._replies[min(len(self.requests), len(self._replies) - 1)]
            self.requests.append(request)
            if callable(reply):
                return reply()
            return httpx2.Response(reply.status_code, headers=reply.headers, content=reply.content)

        return httpx2.MockTransport(handle)


class FixedModel:
    """A ModelFactory that always gives the same model."""

    def __init__(self, model: Model) -> None:
        self._model = model

    def check(self, config: ModelConfig) -> None:
        pass

    @asynccontextmanager
    async def __call__(self, config: ModelConfig, recorder: RunRecorder) -> AsyncIterator[Model]:
        yield self._model


def scripted(turns: Sequence[str | ToolCallPart]) -> ModelFactory:
    return FixedModel(scripted_model(turns))


async def run_scripted(
    *turns: str | ToolCallPart, strategy: Strategy | None = None, **changes: float
) -> RunRecord:
    limits = LIMITS.model_copy(update=changes)
    loop = BenchmarkRunLoop(
        models=scripted(turns),
        gateways=stub_gateway_factory(limits),
        spec=stub_spec(),
        limits=limits,
    )
    return await loop.run(
        case=CASE, strategy=strategy or StubStrategy(), model=STUB_MODEL, attempt=1
    )


async def run_provider(
    config: ModelConfig,
    provider: Provider,
    *,
    ledger: SpendLedger | None = None,
    **changes: float,
) -> RunRecord:
    limits = LIMITS.model_copy(update=changes)
    async with ProviderModels(transport=provider.transport, environ=KEYS) as models:
        loop = BenchmarkRunLoop(
            models=models,
            gateways=stub_gateway_factory(limits),
            spec=stub_spec(),
            limits=limits,
            prices=PRICES,
            ledger=ledger or SpendLedger(Decimal(1000)),
        )
        return await loop.run(case=CASE, strategy=StubStrategy(), model=config, attempt=1)
