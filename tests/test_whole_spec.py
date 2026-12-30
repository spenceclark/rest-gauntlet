"""The head-to-head with the whole API document, with the real Worker."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from pydantic_ai.messages import ToolCallPart
from runner.helpers import CASE, GOOD, KEYS, LIMITS, scripted
from test_code_mode import TOKEN, execute, search, value

from rest_gauntlet.benchmark.setup import WHOLE_SPEC_TOKENS, load_models
from rest_gauntlet.contracts import GatewayOutcome, RunOutcome, RunRecord, Strategy
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.runner import BenchmarkRunLoop, PriceTable, ProviderModels, SpendLedger
from rest_gauntlet.runner.pace import TokenPacer
from rest_gauntlet.spec import load_whole_spec
from rest_gauntlet.strategies.whole_spec import WholeSpecCodeMode, WholeSpecStrategy
from rest_gauntlet.stubs import STUB_MODEL, stub_spec
from rest_gauntlet.stubs.api import ORIGIN

SPEC = load_whole_spec()


def _api(request: httpx2.Request) -> httpx2.Response:
    size = int(request.url.params["limit"])
    return httpx2.Response(200, json=[{"pk": pk, "name": "x" * 1450} for pk in range(size)])


async def run(strategy: Strategy, *turns: str | ToolCallPart, spec: Any = SPEC) -> RunRecord:
    loop = BenchmarkRunLoop(
        models=scripted(turns),
        gateways=http_gateway_factory(
            origin=ORIGIN,
            token=SecretStr(TOKEN),
            limits=LIMITS,
            transport=httpx2.MockTransport(_api),
        ),
        spec=spec,
        limits=LIMITS,
    )
    return await loop.run(case=CASE, strategy=strategy, model=STUB_MODEL, attempt=1)


def test_the_whole_document_has_everything() -> None:
    assert len(SPEC.operations) == 677
    assert len(SPEC.document["paths"]) == 330
    assert len(SPEC.compact_json) == 1_012_141


async def test_the_sandbox_can_resolve_and_search_the_whole_document() -> None:
    code = """async () => {
        const spec = await codemode.spec();
        const paths = Object.entries(spec.paths);
        return [paths.length, paths.flatMap(([, item]) => Object.keys(item)).length,
            JSON.stringify(spec).length];
    }"""
    record = await run(WholeSpecCodeMode(), search(code), execute(code), GOOD)
    assert record.outcome is RunOutcome.COMPLETED, record.error
    for call in record.tool_calls:
        paths, methods, size = value(call)
        assert (paths, methods) == (330, 677)
        assert size > 1_000_000


@pytest.mark.parametrize("failed", [False, True])
async def test_nothing_a_script_returns_is_cut(failed: bool) -> None:
    then = "throw new Error(JSON.stringify(body))" if failed else "return body"
    code = f"""async () => {{
        const {{ body }} = await codemode.request(
            {{ method: "GET", path: "/api/part/", query: {{ limit: 300 }} }});
        {then};
    }}"""
    record = await run(WholeSpecCodeMode(), execute(code), GOOD)
    (call,) = record.tool_calls
    assert call.failed is failed
    assert call.result is not None
    assert len(call.result) > 300 * 1450
    assert "TRUNCATED" not in call.result


@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_both_refuse_the_same_things_in_the_same_words(method: str) -> None:
    code = (
        f"""async () => await codemode.request({{ method: "{method}", path: "/api/user/me/" }})"""
    )
    records = [await run(WholeSpecCodeMode(), execute(code), GOOD)]
    if method == "GET":
        get = ToolCallPart("api_get", {"path": "/api/user/me/"})
        records.append(await run(WholeSpecStrategy(), get, GOOD))
    expected = "enabled here" if method == "GET" else "only GET requests are allowed"
    for record in records:
        assert expected in (record.tool_calls[0].result or "")
        assert [e.outcome for e in record.gateway_events] == [GatewayOutcome.DENIED]


async def test_responses_in_a_are_still_shortened() -> None:
    get = ToolCallPart("api_get", {"path": "/api/part/", "query": {"limit": 100}})
    record = await run(WholeSpecStrategy(), get, GOOD)
    assert record.gateway_events[0].truncated


@pytest.mark.parametrize("strategy", [WholeSpecStrategy(), WholeSpecCodeMode()])
async def test_the_reduced_document_is_refused(strategy: Strategy) -> None:
    record = await run(strategy, GOOD, spec=stub_spec())
    assert record.outcome is RunOutcome.INFRASTRUCTURE_ERROR


async def test_the_real_request_and_its_reservation() -> None:
    sent: list[dict[str, Any]] = []

    def provider(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(400, json={"error": {"message": "no"}})

    model = load_models(_config("models"))["astra-6.3-high"]
    ledger = SpendLedger(Decimal(7))
    async with ProviderModels(transport=httpx2.MockTransport(provider), environ=KEYS) as models:
        loop = BenchmarkRunLoop(
            models=models,
            gateways=http_gateway_factory(origin=ORIGIN, token=SecretStr(TOKEN), limits=LIMITS),
            spec=SPEC,
            limits=LIMITS,
            prices=PriceTable.load(_config("prices")),
            ledger=ledger,
            spec_tokens=WHOLE_SPEC_TOKENS,
        )
        await loop.run(case=CASE, strategy=WholeSpecStrategy(), model=model, attempt=1)
    # It was sent, so the reservation fitted under 7 USD. By bytes alone it would be over 18.
    (body,) = sent
    assert body["model"] == "gpt-6.3-astra"
    assert body["reasoning"]["effort"] == "high"
    assert body["max_output_tokens"] == 25_000
    (text,) = body["input"][0]["content"]
    assert SPEC.compact_json in text["text"]


def test_the_pacer_lets_a_burst_through_then_spaces_requests_out() -> None:
    now = 0.0
    pacer = TokenPacer(1_000_000, now=lambda: now)
    assert [pacer.take(237_500) for _ in range(4)] == [0, 0, 0, 0]
    assert pacer.take(237_500) == pytest.approx(15)
    now = 15.0
    assert pacer.take(237_500) == pytest.approx(15)
    now = 1000.0
    assert pacer.take(5_000_000) == 0


def _config(name: str) -> Path:
    return Path(__file__).parents[1] / f"config/{name}.toml"
