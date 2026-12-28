"""Strategy F with the real Worker, gateway and run loop, over the stub API.

Needs the Worker: `npm ci`, then `npm run build`, in worker/. Skipped without it, except in CI.
"""

import asyncio
import json
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from runner.helpers import CASE, GOOD, LIMITS, scripted

from rest_gauntlet.contracts import (
    Answered,
    GatewayOutcome,
    LimitName,
    ReducedSpec,
    RunOutcome,
    RunRecord,
    ToolCallRecord,
)
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.runner import BenchmarkRunLoop
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.code_mode import CodeModeStrategy, built_workerd
from rest_gauntlet.stubs import STUB_MODEL, stub_api_transport, stub_spec
from rest_gauntlet.stubs.api import ORIGIN

try:
    built_workerd()
except RuntimeError as problem:
    if os.environ.get("CI"):
        raise
    pytest.skip(str(problem), allow_module_level=True)

TOKEN = "inv-secret-token"


def search(code: str) -> ToolCallPart:
    return ToolCallPart("search", {"code": code})


def execute(code: str) -> ToolCallPart:
    return ToolCallPart("execute", {"code": code})


async def run(
    *turns: str | ToolCallPart,
    spec: ReducedSpec | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
    tracer_provider: TracerProvider | None = None,
    **changes: float,
) -> RunRecord:
    limits = LIMITS.model_copy(update=changes)
    loop = BenchmarkRunLoop(
        models=scripted(turns),
        gateways=http_gateway_factory(
            origin=ORIGIN,
            token=SecretStr(TOKEN),
            limits=limits,
            transport=transport or stub_api_transport(),
            tracer_provider=tracer_provider,
        ),
        spec=spec or stub_spec(),
        limits=limits,
        tracer_provider=tracer_provider,
    )
    return await loop.run(case=CASE, strategy=CodeModeStrategy(), model=STUB_MODEL, attempt=1)


def value(call: ToolCallRecord) -> Any:
    assert not call.failed, call.result
    assert call.result is not None
    return json.loads(call.result)


async def test_search_then_execute_answers_a_lookup() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    record = await run(
        search("async () => Object.keys((await codemode.spec()).paths)"),
        execute("""async () => {
            const get = (offset) => codemode.request({
                method: "GET", path: "/api/stock/", query: { part: 1, limit: 1, offset }
            });
            const pages = await Promise.all([get(0), get(1)]);
            const rows = pages.flatMap((page) => page.body.results);
            return { status: pages[0].status, total: rows.reduce((n, r) => n + r.quantity, 0) };
        }"""),
        GOOD,
        tracer_provider=provider,
    )
    assert record.error is None
    assert record.answer == Answered(value=12)
    found, total = record.tool_calls
    assert value(found) == [op.path for op in stub_spec().operations]
    assert value(total) == {"status": 200, "total": 12}
    assert sorted(event.query for event in record.gateway_events) == [
        "part=1&limit=1&offset=0",
        "part=1&limit=1&offset=1",
    ]
    # The HTTP requests belong to the run's trace, although they come back through the Worker.
    assert len({span.context.trace_id for span in exporter.get_finished_spans()}) == 1


async def test_the_whole_reduced_spec_reaches_the_sandbox() -> None:
    spec = load_reduced_spec()
    record = await run(
        search("""async () => {
            const spec = await codemode.spec();
            const { schema } = spec.paths["/api/stock/{id}/"].get.responses[200]
                .content["application/json"];
            return [Object.keys(spec.paths).length, "quantity" in schema.properties];
        }"""),
        search("async () => await codemode.spec()"),
        GOOD,
        spec=spec,
    )
    counted, everything = record.tool_calls
    assert value(counted) == [150, True]
    # Code Mode's own cap on what the model reads matches the shared one.
    assert everything.result is not None
    assert "--- TRUNCATED ---" in everything.result
    assert len(everything.result) <= LIMITS.response_chars


async def test_what_the_model_sees_is_the_same_for_every_run() -> None:
    async def tools() -> list[Any]:
        seen: list[Any] = []

        @asynccontextmanager
        async def model(config: Any, recorder: Any) -> AsyncIterator[Any]:
            def reply(messages: Any, info: Any) -> ModelResponse:
                seen.extend([info.instructions, *info.function_tools])
                return ModelResponse(parts=[TextPart(GOOD)])

            yield FunctionModel(reply)

        loop = BenchmarkRunLoop(
            models=model,  # type: ignore[arg-type]
            gateways=http_gateway_factory(
                origin=ORIGIN, token=SecretStr(TOKEN), limits=LIMITS, transport=stub_api_transport()
            ),
            spec=stub_spec(),
            limits=LIMITS,
        )
        record = await loop.run(case=CASE, strategy=CodeModeStrategy(), model=STUB_MODEL, attempt=1)
        assert record.outcome is RunOutcome.COMPLETED
        return seen

    first, second = await asyncio.gather(tools(), tools())
    assert first == second
    assert first[0] == "Answer the question using the API."
    assert [tool.name for tool in first[1:]] == ["search", "execute"]


async def test_refused_requests_are_errors_the_script_can_catch() -> None:
    attempts = [
        '{ method: "POST", path: "/api/part/", body: { name: "x" } }',
        '{ method: "GET", path: "/api/user/me/" }',
        '{ method: "GET", path: "http://example.com/api/part/" }',
        '{ method: "GET", path: "/api/part/?limit=1" }',
        '{ method: "GET", path: "/api/part/", query: { limit: null } }',
        '{ path: "/api/part/" }',
    ]
    record = await run(
        execute(f"""async () => {{
            const errors = [];
            for (const options of [{", ".join(attempts)}]) {{
                try {{ await codemode.request(options); }} catch (e) {{ errors.push(e.message); }}
            }}
            return errors;
        }}"""),
        execute('async () => codemode.request({ method: "GET", path: "/api/user/me/" })'),
        execute("async () => {"),
        execute('async () => codemode.request({ method: "GET", path: "/api/part/99/" })'),
        GOOD,
    )
    caught, thrown, broken, missing = record.tool_calls
    messages = value(caught)
    assert messages[0] == "only GET requests are allowed"
    assert messages[4:] == [
        "invalid request options: query.limit",
        "invalid request options: method",
    ]
    assert len(messages) == len(attempts)
    assert thrown.failed
    assert "not one of the documented endpoints" in (thrown.result or "")
    assert broken.failed
    # An HTTP error is a result, as it is for the other strategies.
    assert value(missing) == {"status": 404, "body": {"detail": "Not found."}}
    assert record.outcome is RunOutcome.COMPLETED
    assert [(e.outcome, e.method) for e in record.gateway_events] == [
        (GatewayOutcome.DENIED, "POST"),
        *[(GatewayOutcome.DENIED, "GET")] * 4,
        (GatewayOutcome.RESPONSE, "GET"),
    ]


async def test_a_script_can_read_a_shortened_response_and_the_model_is_told() -> None:
    rows = [{"pk": pk, "name": "x" * 90} for pk in range(9)]

    async def handler(request: httpx2.Request) -> httpx2.Response:
        size = int(request.url.params["limit"])
        return httpx2.Response(200, json={"count": 9, "next": None, "results": rows[:size]})

    def count(*sizes: int) -> ToolCallPart:
        return execute(f"""async () => {{
            const seen = [];
            for (const limit of {list(sizes)}) {{
                const r = await codemode.request(
                    {{ method: "GET", path: "/api/part/", query: {{ limit }} }});
                seen.push([r.truncated === true, "response_incomplete" in r.body,
                    r.body.results.length]);
            }}
            return seen;
        }}""")

    record = await run(
        count(9, 2, 8),
        count(2),
        GOOD,
        transport=httpx2.MockTransport(handler),
        response_chars=900,
    )
    cut, whole = record.tool_calls
    seen, notice = value(cut)
    assert [flags[:2] for flags in seen] == [[True, True], [False, False], [True, True]]
    assert 0 < seen[0][2] < 8
    assert seen[1][2] == 2
    assert notice.startswith("Incomplete data: 2 of the API responses")
    assert value(whole) == [[False, False, 2]]


async def test_a_used_up_limit_ends_the_run_even_if_the_script_catches_it() -> None:
    record = await run(
        execute("""async () => {
            for (;;) {
                try { await codemode.request({ method: "GET", path: "/api/part/" }); } catch {}
            }
        }"""),
        GOOD,
        target_requests=3,
    )
    assert record.outcome is RunOutcome.BUDGET_EXCEEDED
    assert record.exhausted_limit is LimitName.TARGET_REQUESTS
    assert [e.outcome for e in record.gateway_events] == [GatewayOutcome.RESPONSE] * 3


@pytest.mark.parametrize("extra", [0, 1])
async def test_one_script_can_use_the_whole_request_limit_at_once(extra: int) -> None:
    limit = LIMITS.target_requests
    record = await run(
        execute(f"""async () => {{
            const get = () => codemode.request({{ method: "GET", path: "/api/part/1/" }});
            const all = await Promise.all(Array.from({{ length: {limit + extra} }}, get));
            return all.filter((r) => r.status === 200).length;
        }}"""),
        GOOD,
    )
    if extra:
        assert record.exhausted_limit is LimitName.TARGET_REQUESTS
    else:
        assert record.outcome is RunOutcome.COMPLETED
        assert value(record.tool_calls[0]) == limit
        assert [e.outcome for e in record.gateway_events] == [GatewayOutcome.RESPONSE] * limit


@pytest.mark.parametrize("waiting", [False, True])
async def test_the_time_limit_ends_a_script_that_never_finishes(waiting: bool) -> None:
    async def hang(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(30)
        raise AssertionError

    code = 'async () => codemode.request({ method: "GET", path: "/api/part/" })'
    started = time.monotonic()
    record = await run(
        execute(code if waiting else "async () => { for (;;) {} }"),
        GOOD,
        transport=httpx2.MockTransport(hang),
        run_seconds=1,
    )
    assert record.exhausted_limit is LimitName.RUN_SECONDS
    assert time.monotonic() - started < 10
    expected = [GatewayOutcome.CANCELLED] if waiting else []
    assert [e.outcome for e in record.gateway_events] == expected


async def test_generated_code_has_no_direct_network_access() -> None:
    connections = 0

    def connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal connections
        connections += 1
        writer.close()

    async with await asyncio.start_server(connected, "127.0.0.1", 0) as canary:
        port = canary.sockets[0].getsockname()[1]
        _, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.close()
        await writer.wait_closed()
        await asyncio.sleep(0.1)
        assert connections == 1, "the canary does not count connections"

        url = f"http://127.0.0.1:{port}/"
        event = "new Promise((ok, no) => { it.on('error', no); it.on(ready, ok); })"
        ways = {
            "fetch": f"await fetch('{url}')",
            "public fetch": "await fetch('https://example.com/')",
            "WebSocket": f"""
                const it = new WebSocket('{url.replace("http", "ws")}');
                await new Promise((ok, no) => {{ it.onopen = ok; it.onerror = no; }});""",
            "sockets": f"""
                const {{ connect }} = await import('cloudflare:sockets');
                await connect('127.0.0.1:{port}').opened;""",
            "node:net": f"""
                const net = await import('node:net');
                const it = net.connect({port}, '127.0.0.1'), ready = 'connect'; await {event};""",
            "node:http": f"""
                const http = await import('node:http');
                const it = http.get('{url}'), ready = 'response'; await {event};""",
        }
        tries = ", ".join(
            f"[{json.dumps(n)}, async () => {{ {code} }}]" for n, code in ways.items()
        )
        script = f"""async () => {{
            const outcomes = {{}};
            for (const [name, attempt] of [{tries}]) {{
                const late = new Promise((ok) => setTimeout(ok, 2000, "no reply"));
                const tried = attempt().then(() => "connected", () => "blocked");
                outcomes[name] = await Promise.race([tried, late]);
            }}
            const {{ env }} = await import('cloudflare:workers');
            return {{ outcomes, env: Object.keys(env), process: Object.keys(process.env) }};
        }}"""
        record = await run(execute(script), search(script), GOOD)
        await asyncio.sleep(0.1)
    for call in record.tool_calls:
        assert value(call) == {
            "outcomes": dict.fromkeys(ways, "blocked"),
            "env": [],
            "process": [],
        }
    assert connections == 1
    assert record.gateway_events == ()


async def test_no_secret_reaches_the_sandbox_or_the_record() -> None:
    record = await run(
        execute("async () => [String(codemode.request), Object.keys(globalThis)]"),
        execute('async () => codemode.request({ method: "GET", path: "/api/part/1/" })'),
        GOOD,
    )
    text = record.model_dump_json()
    assert TOKEN not in text
    assert "Bearer" not in text
    assert "RUN_TOKEN" not in text
