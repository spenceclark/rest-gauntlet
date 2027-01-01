"""The facade behind the real gateway, over stub servers."""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from rest_gauntlet.contracts import (
    GatewayOutcome,
    GatewayResponse,
    Limits,
    Query,
    RequestDenied,
    RunKey,
    StrategyId,
    TargetRequestFailed,
)
from rest_gauntlet.legacy.contract import InvalidRequest, PublicBody, Translator, UpstreamRequest
from rest_gauntlet.legacy.facade import PUBLIC_ORIGIN, FacadeTrace, profile_gateways
from rest_gauntlet.legacy.profiles import Profile

UPSTREAM = "http://127.0.0.1:9999"
KEY = RunKey(case_id="x", strategy=StrategyId.E, model="stub", attempt=1)
LIMITS = Limits(
    run_seconds=10,
    model_requests=5,
    tool_calls=5,
    target_requests=5,
    target_seconds=5,
    target_request_seconds=1,
    target_parallel=2,
    response_chars=2000,
    format_repairs=1,
    provider_retries=0,
)


class Renames:
    """`accountRef` for `customer`, in both directions."""

    def request(self, path: str, params: httpx2.QueryParams) -> UpstreamRequest:
        if "customer" in params:
            raise InvalidRequest(400, json.dumps({"detail": "unknown parameter: customer"}))
        names = {"accountRef": "customer"}
        return UpstreamRequest(
            path,
            httpx2.QueryParams([(names.get(k, k), v) for k, v in params.multi_items()]),
            ("rename-customer",) if "accountRef" in params else (),
        )

    def body(
        self, path: str, params: httpx2.QueryParams, status_code: int, text: str
    ) -> PublicBody:
        return PublicBody(text.replace('"customer"', '"accountRef"'), ("rename-customer",))


class Server:
    """Records what reached the upstream, and answers as told."""

    def __init__(self, answer: Callable[[httpx2.Request], httpx2.Response]) -> None:
        self.requests: list[httpx2.Request] = []
        self.answer = answer

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.answer(request)


async def call(
    server: Server,
    path: str,
    query: Query | None = None,
    *,
    translator: Translator | None = None,
    traces: list[FacadeTrace] | None = None,
) -> GatewayResponse:
    gateways = profile_gateways(
        Profile.LEGACY if translator else Profile.CLEAN,
        LIMITS,
        trace=traces.append if traces is not None else None,
        upstream=UPSTREAM,
        token=SecretStr("real-token"),
        translator=translator,
        transport=httpx2.MockTransport(server),
    )
    async with gateways(KEY) as gateway:
        return await gateway.get(path, query)


def page(request: httpx2.Request) -> httpx2.Response:
    body = {"next": f"{UPSTREAM}/api/part/?offset=1", "results": [{"price": 1.50, "customer": 4}]}
    return httpx2.Response(200, text=json.dumps(body))


async def test_pass_through_changes_only_the_origin() -> None:
    server, traces = Server(page), list[FacadeTrace]()
    response = await call(server, "/api/part/", {"limit": 1, "tags": ["a", "b"]}, traces=traces)
    (request,) = server.requests
    assert str(request.url) == f"{UPSTREAM}/api/part/?limit=1&tags=a&tags=b"
    assert request.headers["authorization"] == "Token real-token"
    sent = page(request).text
    assert response.text == sent.replace(UPSTREAM, PUBLIC_ORIGIN)
    (trace,) = traces
    assert (trace.upstream_bytes, trace.public_bytes) == (len(sent), response.body_bytes)
    assert trace.fault is None


async def test_one_request_is_translated_both_ways() -> None:
    server, traces = Server(page), list[FacadeTrace]()
    response = await call(
        server, "/api/order/so/", {"accountRef": 4}, translator=Renames(), traces=traces
    )
    (request,) = server.requests
    assert request.url.query == b"customer=4"
    assert json.loads(response.text)["results"] == [{"price": 1.5, "accountRef": 4}]
    assert (traces[0].query, traces[0].upstream_query) == ("accountRef=4", "customer=4")
    assert traces[0].applied == ("rename-customer",)


async def test_an_invalid_legacy_request_is_a_4xx_and_goes_no_further() -> None:
    server = Server(page)
    response = await call(server, "/api/order/so/", {"customer": 4}, translator=Renames())
    assert response.status_code == 400
    assert server.requests == []


async def test_a_missing_slash_is_redirected_in_public_terms() -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/"):
            return httpx2.Response(200, json={"pk": 1})
        return httpx2.Response(301, headers={"location": f"{request.url.path}/?customer=4"})

    server = Server(answer)
    response = await call(server, "/api/order/so/1", {"accountRef": 4}, translator=Renames())
    assert response.status_code == 200
    assert [r.url.raw_path for r in server.requests] == [
        b"/api/order/so/1?customer=4",
        b"/api/order/so/1/?customer=4",
    ]


@pytest.mark.parametrize("location", ["http://elsewhere.test/api/part/", "/api/part/", "/admin/"])
async def test_other_redirects_are_faults(location: str) -> None:
    server = Server(lambda _: httpx2.Response(302, headers={"location": location}))
    traces: list[FacadeTrace] = []
    with pytest.raises(TargetRequestFailed):
        await call(server, "/api/part/", traces=traces)
    assert traces[0].fault == "the API redirected somewhere unexpected"
    assert len(server.requests) == 1


class Escapes(Renames):
    def __init__(self, path: str, query: dict[str, Any]) -> None:
        self.to = UpstreamRequest(path, httpx2.QueryParams(query))

    def request(self, path: str, params: httpx2.QueryParams) -> UpstreamRequest:
        return self.to


@pytest.mark.parametrize(
    ("path", "query"), [("/api/user/", {}), ("/api/part/", {"export": "csv"}), ("//x.test/", {})]
)
async def test_a_translation_cannot_leave_the_scope(path: str, query: dict[str, Any]) -> None:
    server, traces = Server(page), list[FacadeTrace]()
    with pytest.raises(TargetRequestFailed):
        await call(server, "/api/part/", translator=Escapes(path, query), traces=traces)
    assert server.requests == []
    assert traces[0].fault is not None
    assert traces[0].fault.startswith("upstream request refused")


@pytest.mark.parametrize(
    ("method", "path", "query"),
    [("POST", "/api/part/", {}), ("GET", "/api/part/", {"export": "csv"}), ("GET", "/x/", {})],
)
async def test_the_gateway_still_refuses_first(
    method: str, path: str, query: dict[str, str]
) -> None:
    server = Server(page)
    gateways = profile_gateways(
        Profile.CLEAN,
        LIMITS,
        upstream=UPSTREAM,
        token=SecretStr("real-token"),
        transport=httpx2.MockTransport(server),
    )
    async with gateways(KEY) as gateway:
        with pytest.raises(RequestDenied):
            await gateway.request(method, path, query)
    assert server.requests == []


async def test_the_response_cap_applies_after_translation() -> None:
    rows = [{"customer": number} for number in range(110)]
    server = Server(lambda _: httpx2.Response(200, text=json.dumps({"results": rows})))
    clean = await call(server, "/api/part/")
    legacy = await call(server, "/api/part/", translator=Renames())
    assert not clean.truncated
    assert legacy.truncated
    assert "response_incomplete" in legacy.text


async def test_the_gateways_time_limit_covers_the_upstream() -> None:
    import asyncio

    class Slow(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(30)
            raise AssertionError

    traces: list[FacadeTrace] = []
    limits = LIMITS.model_copy(update={"target_request_seconds": 0.05})
    gateways = profile_gateways(
        Profile.CLEAN,
        limits,
        trace=traces.append,
        upstream=UPSTREAM,
        token=SecretStr("real-token"),
        transport=Slow(),
    )
    async with gateways(KEY) as gateway:
        with pytest.raises(TargetRequestFailed):
            await gateway.get("/api/part/")
    assert gateway.events[0].outcome is GatewayOutcome.TIMEOUT
    assert traces[0].status_code is None
