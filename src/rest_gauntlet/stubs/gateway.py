"""A minimal gateway over the stub API. Phase 3 builds the real one.

It enforces GET only, the path allow-list and the request count only. It has no time limits,
semaphore or redirect handling.
"""

import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx2

from rest_gauntlet.contracts import (
    ALLOWED_PREFIXES,
    BudgetExceeded,
    GatewayEvent,
    GatewayFactory,
    GatewayOutcome,
    GatewayResponse,
    LimitName,
    Limits,
    Query,
    RequestDenied,
    RunKey,
)
from rest_gauntlet.gateway.shorten import shorten

from .api import ORIGIN, stub_api_transport


class StubGateway:
    def __init__(self, client: httpx2.AsyncClient, limits: Limits) -> None:
        self._client = client
        self._limits = limits
        self._sent = 0
        self._events: list[GatewayEvent] = []

    @property
    def events(self) -> Sequence[GatewayEvent]:
        return tuple(self._events)

    async def get(self, path: str, query: Query | None = None) -> GatewayResponse:
        return await self.request("GET", path, query)

    async def request(self, method: str, path: str, query: Query | None = None) -> GatewayResponse:
        started = datetime.now(UTC)
        reason = None
        if method != "GET":
            reason = "only GET requests are allowed"
        elif (
            not path.startswith(ALLOWED_PREFIXES) or any(c in path for c in "?#\\%") or ".." in path
        ):
            reason = f"path not allowed: {path}"
        elif "export" in (query or {}):
            reason = "the query parameter export is not allowed"
        if reason is not None:
            self._events.append(
                GatewayEvent(
                    outcome=GatewayOutcome.DENIED,
                    method=method,
                    path=path,
                    query="",
                    started_at=started,
                    seconds=0,
                    detail=reason,
                )
            )
            raise RequestDenied(reason)
        if self._sent >= self._limits.target_requests:
            raise BudgetExceeded(LimitName.TARGET_REQUESTS)
        self._sent += 1
        clock = time.perf_counter()
        response = await self._client.get(path, params=dict(query or {}))
        cap = self._limits.response_chars
        result = GatewayResponse(
            status_code=response.status_code,
            content_type=response.headers.get("content-type"),
            text=shorten(response.text, cap),
            truncated=len(response.text) > cap,
            body_bytes=len(response.content),
        )
        self._events.append(
            GatewayEvent(
                outcome=GatewayOutcome.RESPONSE,
                method="GET",
                path=path,
                query=response.request.url.query.decode(),
                started_at=started,
                seconds=time.perf_counter() - clock,
                status_code=result.status_code,
                body_bytes=result.body_bytes,
                truncated=result.truncated,
            )
        )
        return result


def stub_gateway_factory(limits: Limits) -> GatewayFactory:
    @asynccontextmanager
    async def open_gateway(key: RunKey) -> AsyncIterator[StubGateway]:
        async with httpx2.AsyncClient(transport=stub_api_transport(), base_url=ORIGIN) as client:
            yield StubGateway(client, limits)

    return open_gateway
