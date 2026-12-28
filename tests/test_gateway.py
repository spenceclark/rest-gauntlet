import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode
from pydantic import SecretStr
from pydantic_ai.messages import ToolCallPart

from rest_gauntlet.contracts import (
    AnswerKind,
    ApiGateway,
    BudgetExceeded,
    Case,
    Category,
    GatewayFactory,
    GatewayOutcome,
    GatewayResponse,
    LimitName,
    Limits,
    RequestDenied,
    RunKey,
    RunOutcome,
    ScalarSpec,
    Split,
    StrategyId,
    TargetRequestFailed,
)
from rest_gauntlet.contracts.gateway import QueryScalar
from rest_gauntlet.gateway import NOTICE, HttpGateway, Scope, http_gateway_factory
from rest_gauntlet.stubs import (
    STUB_MODEL,
    StubRunLoop,
    StubStrategy,
    scripted_model,
    stub_api_transport,
    stub_gateway_factory,
    stub_spec,
)
from rest_gauntlet.stubs.api import ORIGIN

LIMITS = Limits.load(Path(__file__).parents[1] / "config/limits.toml")
KEY = RunKey(case_id="stub-001", strategy=StrategyId.A, model="stub", attempt=1)
TOKEN = "inv-secret-token"
STUB = stub_api_transport()

type Handler = Callable[[httpx2.Request], Coroutine[None, None, httpx2.Response]]


def factory(
    handler: Handler | None = None,
    *,
    limits: Limits = LIMITS,
    provider: TracerProvider | None = None,
) -> GatewayFactory:
    return http_gateway_factory(
        origin=ORIGIN,
        token=SecretStr(TOKEN),
        limits=limits,
        transport=httpx2.MockTransport(handler) if handler else STUB,
        tracer_provider=provider,
    )


@asynccontextmanager
async def opened(handler: Handler | None = None, **limits: float) -> AsyncIterator[HttpGateway]:
    async with factory(handler, limits=LIMITS.model_copy(update=limits))(KEY) as gateway:
        assert isinstance(gateway, HttpGateway)
        yield gateway


def outcomes(gateway: ApiGateway) -> list[GatewayOutcome]:
    return [event.outcome for event in gateway.events]


class Gate:
    """A stub API that holds every request until it is opened."""

    def __init__(self) -> None:
        self.open = asyncio.Event()
        self.entered = 0
        self.active = 0
        self.most_active = 0

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.entered += 1
        self.active += 1
        self.most_active = max(self.most_active, self.active)
        try:
            await self.open.wait()
            return await STUB.handle_async_request(request)
        finally:
            self.active -= 1

    async def wait_for(self, entered: int) -> None:
        async with asyncio.timeout(5):
            while self.entered < entered:  # noqa: ASYNC110
                await asyncio.sleep(0)


async def settle() -> None:
    for _ in range(50):
        await asyncio.sleep(0)


async def attempt(gateway: ApiGateway) -> GatewayResponse | BudgetExceeded:
    try:
        return await gateway.get("/api/part/")
    except BudgetExceeded as error:
        return error


async def never(request: httpx2.Request) -> httpx2.Response:
    await asyncio.sleep(60)
    raise AssertionError("not cancelled")


# Requests and responses


async def test_get_sends_the_request_and_logs_it() -> None:
    async with opened() as gateway:
        response = await gateway.get("/api/stock/", {"part": 1, "limit": 10})
        missing = await gateway.get("/api/part/99/")
    assert response.status_code == 200
    assert '"count":2' in response.text
    assert not response.truncated
    assert response.body_bytes == len(response.text)
    assert missing.status_code == 404
    first, second = gateway.events
    assert (first.path, first.query, first.status_code) == ("/api/stock/", "part=1&limit=10", 200)
    assert first.body_bytes == response.body_bytes
    assert (second.outcome, second.status_code) == (GatewayOutcome.RESPONSE, 404)


async def test_query_encoding_and_headers() -> None:
    seen: list[httpx2.Request] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=[])

    async with opened(handler) as gateway:
        await gateway.get("/api/part/", {"tag": ["a b", "c&d"], "active": True, "min": 1.5})
    (request,) = seen
    assert request.url.params.multi_items() == [
        ("tag", "a b"),
        ("tag", "c&d"),
        ("active", "true"),
        ("min", "1.5"),
    ]
    assert request.headers["authorization"] == f"Token {TOKEN}"
    assert request.headers["accept"] == "application/json"


async def test_long_responses_are_cut_by_characters_and_logged() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, text="é" * int(request.url.params["n"]))

    async with opened(handler, response_chars=500) as gateway:
        exact = await gateway.get("/api/part/", {"n": 500})
        over = await gateway.get("/api/part/", {"n": 501})
    assert (exact.text, exact.truncated, exact.body_bytes) == ("é" * 500, False, 1000)
    assert (over.truncated, over.body_bytes, over.content_type) == (True, 1002, "application/json")
    assert len(over.text) == 500
    assert set(json.loads(over.text)) == {NOTICE, "text"}
    assert [event.truncated for event in gateway.events] == [False, True]


async def test_connection_failures_let_the_agent_carry_on() -> None:
    calls = 0

    async def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx2.ConnectError(f"no route for {TOKEN}")
        return await STUB.handle_async_request(request)

    async with opened(handler) as gateway:
        with pytest.raises(TargetRequestFailed, match="connection to the API failed"):
            await gateway.get("/api/part/")
        await gateway.get("/api/part/")
    assert outcomes(gateway) == [GatewayOutcome.TRANSPORT_ERROR, GatewayOutcome.RESPONSE]
    assert gateway.events[0].detail == "ConnectError: no route for [redacted]"


# Scope


@pytest.mark.parametrize(
    "path",
    [
        "/api/user/me/",
        "/api/settings/global/",
        "/api/part/1/nothing/",
        "/api/part",
        "/api/",
        "/",
        "",
        "api/part/",
        "/API/part/",
        "/api/part/../user/",
        "/api/part/./1/",
        "/api/part/..",
        "/api/part//1/",
        "/api/part/%2e%2e/user/",
        "/api/part/..%2fuser/",
        "/api/part/\\..\\user/",
        "/api/part/1/\n",
        "/api/part/1/ ",
        "/api/part/\u0661/",
        "/api/part/?limit=1",
        "/api/part/#x",
        "//evil.example/api/part/",
        "http://evil.example/api/part/",
        f"{ORIGIN}/api/part/",
        "/@evil.example/api/part/",
    ],
)
async def test_paths_outside_the_scope_are_never_sent(path: str) -> None:
    gate = Gate()
    async with opened(gate, target_requests=1) as gateway:
        with pytest.raises(RequestDenied):
            await gateway.get(path)
        with pytest.raises(RequestDenied):
            await gateway.get(path)
        assert gate.entered == 0
        gate.open.set()
        await gateway.get("/api/part/")  # Denied attempts did not use the only request.
    assert outcomes(gateway) == [
        GatewayOutcome.DENIED,
        GatewayOutcome.DENIED,
        GatewayOutcome.RESPONSE,
    ]
    assert gateway.events[0].path == path
    assert gateway.events[0].detail


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "get"])
@pytest.mark.parametrize("open_gateway", [factory(), stub_gateway_factory(LIMITS)])
async def test_other_methods_are_denied(open_gateway: GatewayFactory, method: str) -> None:
    async with open_gateway(KEY) as gateway:
        with pytest.raises(RequestDenied, match="only GET"):
            await gateway.request(method, "/api/part/")
        assert (await gateway.request("GET", "/api/part/")).status_code == 200
    denied, sent = gateway.events
    assert (denied.outcome, denied.method) == (GatewayOutcome.DENIED, method)
    assert sent.outcome is GatewayOutcome.RESPONSE


@pytest.mark.parametrize("value", [True, False, "", "csv", ["true", "false"]])
@pytest.mark.parametrize("open_gateway", [factory(), stub_gateway_factory(LIMITS)])
async def test_exports_are_denied(open_gateway: GatewayFactory, value: QueryScalar) -> None:
    async with open_gateway(KEY) as gateway:
        with pytest.raises(RequestDenied, match="export is not allowed"):
            await gateway.get("/api/part/", {"limit": 1, "export": value})
        await gateway.get("/api/part/", {"limit": 1, "search": "export"})
    assert outcomes(gateway) == [GatewayOutcome.DENIED, GatewayOutcome.RESPONSE]


async def test_a_denied_export_is_never_sent_and_is_logged_with_its_query() -> None:
    gate = Gate()
    async with opened(gate) as gateway:
        with pytest.raises(RequestDenied):
            await gateway.get("/api/part/", {"export": True})
    assert gate.entered == 0
    assert gateway.events[0].query == "export=true"


@pytest.mark.parametrize(
    "origin", ["ftp://host", "host:8000", "http://host/api", "http://a:b@host", "http://", ""]
)
def test_bad_origins_are_refused(origin: str) -> None:
    with pytest.raises((ValueError, httpx2.InvalidURL)):
        Scope(origin)


def test_an_empty_token_is_refused() -> None:
    with pytest.raises(ValueError, match="token"):
        http_gateway_factory(origin=ORIGIN, token=SecretStr(""), limits=LIMITS)


def redirecting(location: str) -> Handler:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/part/1":
            return httpx2.Response(301, headers={"location": location})
        assert request.url.host == "inventree.stub"
        return await STUB.handle_async_request(request)

    return handler


@pytest.mark.parametrize("location", ["/api/part/1/", "1/", f"{ORIGIN}:80/api/part/1/?x=1#y"])
async def test_redirects_inside_the_scope_are_followed_and_counted(location: str) -> None:
    async with opened(redirecting(location), target_requests=2) as gateway:
        response = await gateway.get("/api/part/1")
        assert response.status_code == 200
        with pytest.raises(BudgetExceeded):
            await gateway.get("/api/part/")
    assert [event.status_code for event in gateway.events] == [301, 200]


@pytest.mark.parametrize(
    "location",
    [
        "http://evil.example/api/part/1/",
        "//evil.example/api/part/1/",
        "https://inventree.stub/api/part/1/",
        "http://inventree.stub:8000/api/part/1/",
        "http://user@inventree.stub/api/part/1/",
        "/api/user/me/",
        "/api/part/../user/me/",
        "/api/part/%2e%2e/user/",
        "/api/part/1/?export=true",
        "/api/part/1/?%65xport=true",
        "http://[bad/",
    ],
)
async def test_redirects_outside_the_scope_are_denied(location: str) -> None:
    async with opened(redirecting(location)) as gateway:
        with pytest.raises(RequestDenied, match="redirected outside"):
            await gateway.get("/api/part/1")
    assert outcomes(gateway) == [GatewayOutcome.RESPONSE, GatewayOutcome.DENIED]
    assert gateway.events[1].path == location


async def test_redirect_loops_end() -> None:
    async with opened(redirecting("/api/part/1")) as gateway:
        with pytest.raises(TargetRequestFailed, match="too many redirects"):
            await gateway.get("/api/part/1")
    assert len(gateway.events) == 6


# Limits


async def test_the_request_limit_is_sticky() -> None:
    async with opened(target_requests=3) as gateway:
        for _ in range(3):
            await gateway.get("/api/part/")
        for _ in range(2):
            with pytest.raises(BudgetExceeded) as caught:
                await gateway.get("/api/part/")
            assert caught.value.limit is LimitName.TARGET_REQUESTS
    assert len(gateway.events) == 3


async def test_slots_are_reserved_before_dispatch_and_the_limit_cancels_the_rest() -> None:
    gate = Gate()
    async with opened(gate) as gateway:
        tasks = [asyncio.create_task(gateway.get("/api/part/")) for _ in range(100)]
        await gate.wait_for(4)
        await settle()
        assert gate.entered == 4  # 96 are queued, but all 100 slots are taken.
        assert not any(task.done() for task in tasks)
        with pytest.raises(BudgetExceeded):
            await gateway.get("/api/part/")
        results = await asyncio.gather(*tasks, return_exceptions=True)
    assert {type(result) for result in results} == {BudgetExceeded}
    assert gate.entered == 4
    assert gate.active == 0
    assert outcomes(gateway) == [GatewayOutcome.CANCELLED] * 4


async def test_exactly_one_hundred_concurrent_requests_succeed_four_at_a_time() -> None:
    gate = Gate()
    async with opened(gate) as gateway:
        tasks = [asyncio.create_task(gateway.get("/api/part/")) for _ in range(100)]
        await gate.wait_for(4)
        gate.open.set()
        responses = await asyncio.gather(*tasks)
        with pytest.raises(BudgetExceeded):
            await gateway.get("/api/part/")
    assert all(response.status_code == 200 for response in responses)
    assert gate.entered == 100
    assert gate.most_active == 4


async def test_a_slow_request_times_out_alone() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        return await (never(request) if "slow" in request.url.params else answer(request))

    async with opened(handler, target_request_seconds=0.5) as gateway:
        slow = asyncio.create_task(gateway.get("/api/part/", {"slow": 1}))
        assert (await gateway.get("/api/part/")).status_code == 200
        with pytest.raises(TargetRequestFailed, match=r"longer than 0\.5 s"):
            await slow
        assert (await gateway.get("/api/part/")).status_code == 200
    assert outcomes(gateway) == [
        GatewayOutcome.RESPONSE,
        GatewayOutcome.TIMEOUT,
        GatewayOutcome.RESPONSE,
    ]
    assert 0.45 < gateway.events[1].seconds < 5


async def answer(request: httpx2.Request) -> httpx2.Response:
    return await STUB.handle_async_request(request)


async def test_overlapping_requests_share_the_cumulative_time_limit() -> None:
    async with opened(never, target_seconds=2) as gateway:
        started = time.perf_counter()
        results = await asyncio.gather(
            *(gateway.get("/api/part/") for _ in range(6)), return_exceptions=True
        )
        elapsed = time.perf_counter() - started
        with pytest.raises(BudgetExceeded):
            await gateway.get("/api/part/")
    assert all(
        isinstance(result, BudgetExceeded) and result.limit is LimitName.TARGET_SECONDS
        for result in results
    )
    assert 0.45 < elapsed < 1.9  # Four at once, so 2 s goes in about 0.5 s.
    assert outcomes(gateway) == [GatewayOutcome.CANCELLED] * 4
    assert sum(event.seconds for event in gateway.events) > 1.9


async def test_time_adds_up_over_sequential_requests_but_not_between_them() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(0.2)
        return await answer(request)

    async with opened(handler, target_seconds=1) as gateway:
        await gateway.get("/api/part/")
        await asyncio.sleep(1.2)  # Idle time is free.
        await gateway.get("/api/part/")
        results = [await attempt(gateway) for _ in range(5)]
    caught = results[-1]
    assert isinstance(caught, BudgetExceeded)
    assert caught.limit is LimitName.TARGET_SECONDS
    assert outcomes(gateway)[-1] is GatewayOutcome.CANCELLED


async def test_waiting_for_a_place_is_not_charged_or_timed_out() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(0.2)
        return await answer(request)

    async with opened(handler, target_parallel=1, target_request_seconds=0.9) as gateway:
        await asyncio.gather(*(gateway.get("/api/part/") for _ in range(5)))
    assert outcomes(gateway) == [GatewayOutcome.RESPONSE] * 5


async def test_each_run_gets_fresh_limits() -> None:
    open_gateway = factory(limits=LIMITS.model_copy(update={"target_requests": 1}))
    for _ in range(2):
        async with open_gateway(KEY) as gateway:
            await gateway.get("/api/part/")
            assert len(gateway.events) == 1


# Cancellation


async def test_cancelling_the_caller_logs_the_request_and_frees_its_place() -> None:
    gate = Gate()
    async with opened(gate, target_parallel=1, target_requests=2) as gateway:
        active = asyncio.create_task(gateway.get("/api/part/"))
        await gate.wait_for(1)
        queued = asyncio.create_task(gateway.get("/api/part/"))
        await settle()
        queued.cancel()
        active.cancel()
        results = await asyncio.gather(active, queued, return_exceptions=True)
        assert {type(result) for result in results} == {asyncio.CancelledError}
        gate.open.set()
        await gateway.get("/api/part/")  # The queued call was never sent, so its slot is free.
    assert outcomes(gateway) == [GatewayOutcome.CANCELLED, GatewayOutcome.RESPONSE]


async def test_leaving_the_context_cancels_outstanding_work_and_completes_the_log() -> None:
    gate = Gate()
    async with opened(gate) as gateway:
        tasks = [asyncio.create_task(gateway.get("/api/part/")) for _ in range(6)]
        await gate.wait_for(4)
    assert gate.active == 0
    assert outcomes(gateway) == [GatewayOutcome.CANCELLED] * 4
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert {type(result) for result in results} == {TargetRequestFailed}
    with pytest.raises(TargetRequestFailed, match="run has ended"):
        await gateway.get("/api/part/")


# Spans and redaction


async def test_each_request_sent_has_one_span() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    async def handler(request: httpx2.Request) -> httpx2.Response:
        return await (never(request) if "slow" in request.url.params else answer(request))

    open_gateway = factory(
        handler,
        provider=provider,
        limits=LIMITS.model_copy(update={"target_request_seconds": 0.5}),
    )
    async with open_gateway(KEY) as gateway:
        with provider.get_tracer("test").start_as_current_span("tool") as parent:
            await gateway.get("/api/part/", {"limit": 1, "search": TOKEN})
            await gateway.get("/api/part/99/")
            with pytest.raises(TargetRequestFailed):
                await gateway.get("/api/part/", {"slow": 1})
            with pytest.raises(RequestDenied):
                await gateway.get("/api/user/me/")
    ok, missing, slow, _ = exporter.get_finished_spans()
    assert ok.kind is SpanKind.CLIENT
    assert ok.parent is not None
    assert ok.parent.span_id == parent.get_span_context().span_id
    assert ok.attributes is not None
    assert ok.attributes["url.query"] == "limit=1&search=[redacted]"
    assert ok.attributes["http.response.status_code"] == 200
    assert ok.attributes["rest_gauntlet.run"] == str(KEY)
    assert ok.status.status_code is StatusCode.UNSET
    assert (missing.attributes or {})["error.type"] == "404"
    assert (slow.attributes or {})["error.type"] == "timeout"
    assert slow.status.status_code is StatusCode.ERROR
    assert TOKEN not in "".join(span.to_json() for span in exporter.get_finished_spans())


async def test_the_token_never_reaches_responses_events_or_errors() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=dict(request.headers))

    async with opened(handler) as gateway:
        response = await gateway.get("/api/part/", {"q": TOKEN})
        with pytest.raises(RequestDenied) as caught:
            await gateway.get(f"/api/user/{TOKEN}/", {"q": TOKEN})
    assert "[redacted]" in response.text
    logged = response.text + str(caught.value) + "".join(map(repr, gateway.events))
    assert TOKEN not in logged


# Over a real connection


async def test_a_slow_body_counts_towards_the_request_limit() -> None:
    disconnected = asyncio.Event()

    async def drip(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
        try:
            while not reader.at_eof():
                writer.write(b"x")
                await writer.drain()
                await asyncio.sleep(0.01)
        except ConnectionError:
            pass
        finally:
            writer.close()
            disconnected.set()

    async with await asyncio.start_server(drip, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        open_gateway = http_gateway_factory(
            origin=f"http://127.0.0.1:{port}",
            token=SecretStr(TOKEN),
            limits=LIMITS.model_copy(update={"target_request_seconds": 0.3}),
        )
        async with open_gateway(KEY) as gateway:
            with pytest.raises(TargetRequestFailed):
                await gateway.get("/api/part/")
            async with asyncio.timeout(5):
                await disconnected.wait()
    assert outcomes(gateway) == [GatewayOutcome.TIMEOUT]


async def test_idle_connections_are_dropped_before_the_server_closes_them() -> None:
    connections = 0

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal connections
        connections += 1
        try:
            while True:
                await reader.readuntil(b"\r\n\r\n")
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        open_gateway = http_gateway_factory(
            origin=f"http://127.0.0.1:{port}", token=SecretStr(TOKEN), limits=LIMITS
        )
        async with open_gateway(KEY) as gateway:
            await gateway.get("/api/part/")
            await gateway.get("/api/part/")
            assert connections == 1
            await asyncio.sleep(1.2)  # InvenTree's server waits 2 seconds
            await gateway.get("/api/part/")
            assert connections == 2


# With the run loop


@pytest.mark.parametrize(
    ("changes", "outcome", "limit"),
    [
        ({}, RunOutcome.COMPLETED, None),
        ({"target_requests": 1}, RunOutcome.BUDGET_EXCEEDED, LimitName.TARGET_REQUESTS),
    ],
)
async def test_it_replaces_the_stub_gateway(
    changes: dict[str, float], outcome: RunOutcome, limit: LimitName | None
) -> None:
    limits = LIMITS.model_copy(update=changes)
    stock = ToolCallPart("api_get", {"path": "/api/stock/", "query": {"part": 1, "limit": 10}})
    denied = ToolCallPart("api_get", {"path": "/api/user/me/"})
    loop = StubRunLoop(
        model=scripted_model([stock, denied, stock, '{"status": "answered", "value": 12}']),
        gateways=factory(limits=limits),
        spec=stub_spec(),
        limits=limits,
    )
    case = Case(
        id="stub-001",
        split=Split.DEV,
        category=Category.AGGREGATION,
        template_id="stub",
        question="How many units of part W-1 are physically in stock?",
        answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
    )
    record = await loop.run(case=case, strategy=StubStrategy(), model=STUB_MODEL, attempt=1)
    assert (record.outcome, record.exhausted_limit) == (outcome, limit)
    assert [event.outcome for event in record.gateway_events][:2] == [
        GatewayOutcome.RESPONSE,
        GatewayOutcome.DENIED,
    ]
    assert len(record.gateway_events) == (3 if limit is None else 2)
