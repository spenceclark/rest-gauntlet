"""Strategy E through the real run loop and gateway, over the stub API."""

import asyncio
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from pydantic_ai import RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.usage import RunUsage
from runner.helpers import (
    ANTHROPIC_TEXT,
    CASE,
    CHAT_TEXT,
    DEEPSEEK,
    GOOD,
    HAIKU,
    KEYS,
    LIMITS,
    LUNA,
    OPENAI_TEXT,
    QWEN,
    FixedModel,
    Provider,
    anthropic_reply,
    openai_reply,
    openrouter_reply,
)

from rest_gauntlet.contracts import (
    GatewayOutcome,
    LimitName,
    ModelConfig,
    ReducedSpec,
    RunKey,
    RunOutcome,
    RunRecord,
    StrategyContext,
    StrategyId,
)
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.runner import BenchmarkRunLoop, ProviderModels
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.generated_tools import GeneratedTools
from rest_gauntlet.stubs import STUB_MODEL, stub_api_transport, stub_spec
from rest_gauntlet.stubs.api import ORIGIN

KEY = RunKey(case_id="e", strategy=StrategyId.E, model="stub", attempt=1)
TOKEN = SecretStr("inv-secret-token")
TOKENS = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
CHAT_TOKENS = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
type Handler = Callable[[httpx2.Request], Any]


async def definitions(spec: ReducedSpec) -> tuple[str, list[ToolDefinition]]:
    gateways = http_gateway_factory(origin=ORIGIN, token=TOKEN, limits=LIMITS)
    context = RunContext[None](deps=None, model=TestModel(), usage=RunUsage())
    async with (
        gateways(KEY) as gateway,
        GeneratedTools().open(StrategyContext(gateway, spec)) as bundle,
    ):
        (toolset,) = bundle.toolsets
        tools = await toolset.get_tools(context)
        return bundle.instructions, [tool.tool_def for tool in tools.values()]


async def run(
    *turns: str | Sequence[ToolCallPart], handler: Handler | None = None, **changes: float
) -> tuple[RunRecord, list[Any]]:
    """Runs the turns, repeating the last. Returns the record and what the model saw."""
    seen: list[Any] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1]
        assert isinstance(last, ModelRequest)
        seen.extend(part.content for part in last.parts if isinstance(part, ToolReturnPart))
        done = sum(isinstance(m, ModelResponse) for m in messages)
        turn = turns[min(done, len(turns) - 1)]
        return ModelResponse(parts=[TextPart(turn)] if isinstance(turn, str) else list(turn))

    limits = LIMITS.model_copy(update=changes)
    transport = httpx2.MockTransport(handler) if handler else stub_api_transport()
    loop = BenchmarkRunLoop(
        models=FixedModel(FunctionModel(reply)),
        gateways=http_gateway_factory(
            origin=ORIGIN, token=TOKEN, limits=limits, transport=transport
        ),
        spec=stub_spec(),
        limits=limits,
    )
    record = await loop.run(case=CASE, strategy=GeneratedTools(), model=STUB_MODEL, attempt=1)
    return record, seen


def call(name: str, **arguments: Any) -> ToolCallPart:
    return ToolCallPart(name, arguments)


async def test_every_operation_is_a_tool_and_none_is_deferred() -> None:
    spec = load_reduced_spec()
    instructions, tools = await definitions(spec)
    assert instructions == "Answer the question using the API."
    assert len(tools) == len({tool.name for tool in tools}) == 150
    # FastMCP's own names: the operation ID up to a double underscore.
    assert {tool.name for tool in tools} == {
        operation.operation_id.split("__")[0] for operation in spec.operations
    }
    assert not any(tool.defer_loading for tool in tools)
    # Names and schemas every provider accepts: no references left to resolve.
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tool.name) for tool in tools)
    assert "$ref" not in json.dumps([tool.parameters_json_schema for tool in tools])
    for operation, tool in zip(spec.operations, sorted_like(spec, tools), strict=True):
        item = spec.document["paths"][operation.path]["get"]
        names = {parameter["name"] for parameter in item.get("parameters", [])}
        assert set(tool.parameters_json_schema.get("properties", {})) == names


def sorted_like(spec: ReducedSpec, tools: list[ToolDefinition]) -> list[ToolDefinition]:
    by_name = {tool.name: tool for tool in tools}
    return [by_name[operation.operation_id.split("__")[0]] for operation in spec.operations]


async def test_the_prompt_prefix_is_identical_on_every_open() -> None:
    first, second = [await definitions(load_reduced_spec()) for _ in range(2)]
    assert repr(first) == repr(second)
    # Pinned, because a resumed schedule is a new process. Change it only on purpose.
    prefix = [(tool.name, tool.description, tool.parameters_json_schema) for tool in first[1]]
    digest = hashlib.sha256(json.dumps([first[0], prefix]).encode()).hexdigest()
    assert digest == "b27e6a9714c87eada1fca34ccfda003245b1c12126f6492f7fe158bbba6520aa"


async def test_a_lookup_returns_the_json_body() -> None:
    record, seen = await run([call("stock_list", limit=10, part=1)], GOOD)
    assert record.outcome is RunOutcome.COMPLETED
    assert [row["pk"] for row in seen[0]["results"]] == [10, 11]
    (event,) = record.gateway_events
    assert (event.path, event.query) == ("/api/stock/", "limit=10&part=1")


async def test_calls_in_one_turn_all_run() -> None:
    calls = [call("part_retrieve", id=i) for i in (1, 2, 3)]
    record, seen = await run(calls, GOOD)
    assert [body["pk"] for body in seen] == [1, 2, 3]
    assert len(record.gateway_events) == 3


async def test_runs_at_the_same_time_stay_apart() -> None:
    results = await asyncio.gather(*(run([call("part_retrieve", id=i)], GOOD) for i in (1, 2, 3)))
    for i, (record, seen) in enumerate(results, start=1):
        assert [body["pk"] for body in seen] == [i]
        assert [event.path for event in record.gateway_events] == [f"/api/part/{i}/"]


async def test_a_bare_list_reaches_the_model_as_a_list() -> None:
    record, seen = await run(
        [call("part_list")], GOOD, handler=lambda _: httpx2.Response(200, json=[{"pk": 1}])
    )
    assert record.outcome is RunOutcome.COMPLETED
    assert seen == [[{"pk": 1}]]


@pytest.mark.parametrize("body", [{"count": 9, "results": ["é" * 99] * 9}, ["é" * 99] * 9])
async def test_a_truncated_body_is_readable_and_marked(body: Any) -> None:
    record, seen = await run(
        [call("part_list")],
        GOOD,
        handler=lambda _: httpx2.Response(200, json=body),
        response_chars=800,
    )
    (result,) = seen
    assert "of the 9 items" in result["response_incomplete"]
    kept = result["results" if isinstance(body, dict) else "items"]
    assert 0 < len(kept) < 9
    assert set(kept) == {"é" * 99}
    assert not record.tool_calls[0].failed
    assert record.gateway_events[0].truncated


async def test_an_error_status_is_a_failed_call_the_model_can_read() -> None:
    record, seen = await run([call("part_retrieve", id=99)], GOOD)
    assert record.outcome is RunOutcome.COMPLETED
    assert record.tool_calls[0].failed
    assert "404" in seen[0]
    assert "Not found." in seen[0]


async def test_a_path_value_cannot_leave_its_operation() -> None:
    record, _ = await run(
        [call("part_retrieve", id="../stock"), call("part_retrieve", id="1?x=1")], GOOD
    )
    assert record.outcome is RunOutcome.COMPLETED
    assert [c.failed for c in record.tool_calls] == [True, True]
    assert all(e.outcome is GatewayOutcome.DENIED for e in record.gateway_events)


async def test_a_lost_connection_is_a_failed_call() -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    record, seen = await run([call("part_list")], GOOD, handler=fail)
    assert record.outcome is RunOutcome.COMPLETED
    assert record.tool_calls[0].failed
    assert seen == ["the connection to the API failed"]


@pytest.mark.parametrize("together", [True, False])
async def test_an_exhausted_limit_ends_the_run(together: bool) -> None:
    first, second = call("part_list"), call("part_list")
    turns = [[first, second]] if together else [[first], [second]]
    record, _ = await run(*turns, target_requests=1)
    assert record.outcome is RunOutcome.BUDGET_EXCEEDED
    assert record.exhausted_limit is LimitName.TARGET_REQUESTS
    assert len(record.gateway_events) == 1


async def test_a_slow_request_ends_with_the_run() -> None:
    async def hang(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(60)
        raise AssertionError("not cancelled")

    async with asyncio.timeout(10):
        record, _ = await run([call("part_list")], GOOD, handler=hang, run_seconds=0.5)
    assert record.exhausted_limit is LimitName.RUN_SECONDS
    assert [e.outcome for e in record.gateway_events] == [GatewayOutcome.CANCELLED]


@pytest.mark.parametrize(
    ("config", "answer"),
    [
        (HAIKU, anthropic_reply(ANTHROPIC_TEXT, usage=TOKENS)),
        (LUNA, openai_reply(OPENAI_TEXT, usage=TOKENS)),
        (DEEPSEEK, openrouter_reply(CHAT_TEXT, CHAT_TOKENS)),
        (QWEN, openrouter_reply(CHAT_TEXT, CHAT_TOKENS)),
    ],
    ids=["anthropic", "openai", "deepseek", "qwen"],
)
async def test_each_provider_is_sent_all_the_tools(
    config: ModelConfig, answer: httpx2.Response
) -> None:
    provider = Provider(answer)
    async with ProviderModels(transport=provider.transport, environ=KEYS) as models:
        loop = BenchmarkRunLoop(
            models=models,
            gateways=http_gateway_factory(origin=ORIGIN, token=TOKEN, limits=LIMITS),
            spec=load_reduced_spec(),
            limits=LIMITS,
        )
        record = await loop.run(case=CASE, strategy=GeneratedTools(), model=config, attempt=1)
    assert record.outcome is RunOutcome.COMPLETED, record.error
    (body,) = provider.bodies
    assert len(body["tools"]) == 150
    assert "defer_loading" not in json.dumps(body)
