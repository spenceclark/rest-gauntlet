"""Strategy F2 with the real Worker, over a stand-in API."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel
from runner.helpers import CASE, GOOD, LIMITS, scripted
from test_code_mode import TOKEN, execute, value

from rest_gauntlet.contracts import RunOutcome, RunRecord, Strategy
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.runner import BenchmarkRunLoop
from rest_gauntlet.strategies.code_mode import CodeModeStrategy
from rest_gauntlet.strategies.code_mode_full import MODEL_CHARS, UNTRUE, FullResponseCodeMode
from rest_gauntlet.stubs import STUB_MODEL, stub_spec
from rest_gauntlet.stubs.api import ORIGIN


def _api(request: httpx2.Request) -> httpx2.Response:
    size = int(request.url.params["limit"])
    return httpx2.Response(200, json=[{"pk": pk, "name": "x" * 1450} for pk in range(size)])


async def run(strategy: Strategy, models: Any) -> RunRecord:
    loop = BenchmarkRunLoop(
        models=models,
        gateways=http_gateway_factory(
            origin=ORIGIN,
            token=SecretStr(TOKEN),
            limits=LIMITS,
            transport=httpx2.MockTransport(_api),
        ),
        spec=stub_spec(),
        limits=LIMITS,
    )
    return await loop.run(case=CASE, strategy=strategy, model=STUB_MODEL, attempt=1)


def get(size: int, then: str) -> str:
    return f"""async () => {{
        const get = () => codemode.request(
            {{ method: "GET", path: "/api/part/", query: {{ limit: {size} }} }});
        {then}
    }}"""


# 5,000 items are 7.4 MB, a little more than the longest response in the fixture.
async def test_scripts_read_whole_responses() -> None:
    record = await run(
        FullResponseCodeMode(),
        scripted(
            [
                execute(
                    get(
                        5000,
                        """const all = await Promise.all([get(), get(), get(), get()]);
                        return all.map((r) => [Object.keys(r), r.body.length]);""",
                    )
                ),
                GOOD,
            ]
        ),
    )
    assert record.outcome is RunOutcome.COMPLETED, record.error
    (call,) = record.tool_calls
    assert value(call) == [[["status", "body"], 5000]] * 4
    assert len(record.gateway_events) == 4
    assert not any(event.truncated for event in record.gateway_events)
    assert min(event.body_bytes or 0 for event in record.gateway_events) > 7_000_000


@pytest.mark.parametrize(
    ("then", "failed"),
    [
        ("return (await get()).body;", False),
        ("throw new Error(JSON.stringify((await get()).body));", True),
    ],
)
async def test_what_the_model_reads_is_still_capped(then: str, failed: bool) -> None:
    record = await run(FullResponseCodeMode(), scripted([execute(get(100, then)), GOOD]))
    (call,) = record.tool_calls
    assert call.failed is failed
    assert call.result is not None
    # The run loop adds a short line of its own to an error.
    assert MODEL_CHARS // 2 < len(call.result) < MODEL_CHARS + 200


async def test_only_the_untrue_sentence_differs_from_f() -> None:
    async def seen(strategy: Strategy) -> str:
        found: list[Any] = []

        @asynccontextmanager
        async def model(config: Any, recorder: Any) -> AsyncIterator[Any]:
            def reply(messages: Any, info: Any) -> ModelResponse:
                tools = [
                    (t.name, t.description, t.parameters_json_schema) for t in info.function_tools
                ]
                found.append([info.instructions, tools])
                return ModelResponse(parts=[TextPart(GOOD)])

            yield FunctionModel(reply)

        model.check = lambda config: None  # type: ignore[attr-defined]
        await run(strategy, model)
        return json.dumps(found)

    f, f2 = await asyncio.gather(seen(CodeModeStrategy()), seen(FullResponseCodeMode()))
    assert f.count(UNTRUE) == 1
    assert f2 == f.replace(UNTRUE, "")
