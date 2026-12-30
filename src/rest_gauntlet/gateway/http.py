"""The real gateway: scope checks, per-run limits, the response cap, events and spans.

How the limits work:

- A request slot is reserved before waiting for one of the parallel places, so queued calls
  cannot overshoot the limit. Every redirect hop is a request of its own.
- Time is charged from dispatch to the end of the body. Queueing is free. Overlapping requests
  are each charged in full, so four at once use the cumulative limit four times as fast.
- When a limit runs out, everything outstanding is cancelled, and that call and all later ones
  raise BudgetExceeded. Using the last of a limit is fine; needing more is not.

Every event other than DENIED is one request that was sent. Calls refused or cancelled before
dispatch because a limit ran out have no event: the run record names the limit.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import NoReturn

import httpx2
from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode, Tracer, TracerProvider
from pydantic import SecretStr

from rest_gauntlet.contracts import (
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
    StrategyId,
    TargetRequestFailed,
)

from .scope import NOT_ENABLED, Scope
from .shorten import shorten

MAX_REDIRECTS = 5

# Their scripts get whole responses. What F2's model reads is still capped, by the strategy.
WHOLE_RESPONSES = frozenset({StrategyId.F2, StrategyId.F_ALL})
# They read the whole API document, so a refused path may well be a documented one.
WHOLE_DOCUMENT = frozenset({StrategyId.A_ALL, StrategyId.F_ALL})

# InvenTree's server closes a connection after 2 idle seconds. Reusing one as it closes fails the
# request, so drop idle connections well before that. The other values are the client's defaults.
_CONNECTIONS = httpx2.Limits(
    max_connections=100, max_keepalive_connections=20, keepalive_expiry=1.0
)


class HttpGateway:
    """Scoped to one run and one event loop. Open it with `http_gateway_factory`."""

    def __init__(
        self,
        *,
        client: httpx2.AsyncClient,
        scope: Scope,
        limits: Limits,
        token: SecretStr,
        tracer: Tracer,
        key: RunKey,
    ) -> None:
        self._client = client
        self._scope = scope
        self._limits = limits
        self._token = token
        self._tracer = tracer
        self._key = key
        self._cap = None if key.strategy in WHOLE_RESPONSES else limits.response_chars
        self._loop = asyncio.get_running_loop()
        self._events: list[GatewayEvent] = []

        self._stopped = False
        self._exhausted: LimitName | None = None
        self._reserved = 0
        self._parallel = asyncio.Semaphore(limits.target_parallel)

        # Cumulative time, brought up to date whenever the number of active requests changes.
        self._spent = 0.0
        self._active = 0
        self._charged_at = self._loop.time()
        self._budget_timer: asyncio.TimerHandle | None = None

        # One per queued or active call. Expiring them is how outstanding work is cancelled.
        self._outstanding: set[asyncio.Timeout] = set()
        self._idle = asyncio.Event()
        self._idle.set()

    @property
    def events(self) -> Sequence[GatewayEvent]:
        """In order of completion. Complete once the context has been left."""
        return tuple(self._events)

    async def get(self, path: str, query: Query | None = None) -> GatewayResponse:
        return await self.request("GET", path, query)

    async def request(self, method: str, path: str, query: Query | None = None) -> GatewayResponse:
        """Like `get`, for callers that receive a method. Anything but GET is denied."""
        params = httpx2.QueryParams(
            {
                name: list(value) if isinstance(value, list | tuple) else value
                for name, value in (query or {}).items()
            }
        )
        if reason := self._scope.refusal(method, path) or self._scope.query_refusal(params):
            self._deny(method, path, str(params), reason)
        url = self._scope.origin.copy_with(path=path, params=params)
        for _ in range(MAX_REDIRECTS + 1):
            response = await self._send(url)
            if not response.has_redirect_location:
                return self._result(response)
            url = self._redirect(url, response.headers["location"])
        raise TargetRequestFailed("too many redirects")

    async def close(self) -> None:
        """Cancel outstanding work and wait until its events are logged."""
        self._stop(None)
        await self._idle.wait()

    # Scope

    def _deny(self, method: str, path: str, query: str, reason: str) -> NoReturn:
        self._log(GatewayOutcome.DENIED, method, path, query, datetime.now(UTC), 0, detail=reason)
        raise RequestDenied(reason)

    def _redirect(self, url: httpx2.URL, location: str) -> httpx2.URL:
        try:
            target = url.join(location)
            if self._scope.allows_redirect(target):
                return target.copy_with(fragment=None)
        except httpx2.InvalidURL:
            pass
        self._deny("GET", location, "", "the API redirected outside the allowed scope")

    # Limits

    def _reserve(self) -> None:
        self._check()
        if self._reserved >= self._limits.target_requests:
            self._stop(LimitName.TARGET_REQUESTS)
        self._check()
        self._reserved += 1

    def _check(self) -> None:
        """Raise if the run has stopped or has no target time left."""
        if not self._stopped:
            self._charge(0)
            if self._spent >= self._limits.target_seconds:
                self._stop(LimitName.TARGET_SECONDS)
        if self._stopped:
            raise self._ending()

    def _ending(self) -> Exception:
        if self._exhausted is not None:
            return BudgetExceeded(self._exhausted)
        return TargetRequestFailed("the run has ended")

    def _charge(self, change: int) -> float:
        """Charge time so far, then add or remove active requests. Returns the time now."""
        now = self._loop.time()
        self._spent += self._active * (now - self._charged_at)
        self._charged_at = now
        self._active += change
        if self._budget_timer is not None:
            self._budget_timer.cancel()
            self._budget_timer = None
        if self._active and not self._stopped:
            left = max(0.0, self._limits.target_seconds - self._spent)
            self._budget_timer = self._loop.call_at(
                now + left / self._active, self._stop, LimitName.TARGET_SECONDS
            )
        return now

    def _stop(self, exhausted: LimitName | None) -> None:
        """Cancel everything outstanding. The first reason given is the one reported."""
        if self._stopped:
            return
        self._stopped = True
        self._exhausted = exhausted
        for timeout in self._outstanding:
            if not timeout.expired():
                timeout.reschedule(self._loop.time())

    # Requests

    async def _send(self, url: httpx2.URL) -> httpx2.Response:
        """Send one request, once a parallel place is free."""
        self._reserve()
        seconds = self._limits.target_request_seconds
        dispatched = False
        try:
            async with asyncio.timeout(None) as timeout:
                self._outstanding.add(timeout)
                self._idle.clear()
                try:
                    async with self._parallel:
                        self._check()
                        dispatched = True
                        timeout.reschedule(self._loop.time() + seconds)
                        return await self._dispatch(url, timeout)
                finally:
                    self._outstanding.discard(timeout)
                    if not self._outstanding:
                        self._idle.set()
        except TimeoutError:
            if self._stopped:
                raise self._ending() from None
            raise TargetRequestFailed(f"the request took longer than {seconds:g} s") from None
        finally:
            if not dispatched:
                self._reserved -= 1

    async def _dispatch(self, url: httpx2.URL, deadline: asyncio.Timeout) -> httpx2.Response:
        path, query = url.path, url.query.decode("ascii")
        started_at = datetime.now(UTC)
        response: httpx2.Response | None = None
        outcome = GatewayOutcome.CANCELLED
        detail: str | None = None
        with self._tracer.start_as_current_span(
            "GET",
            kind=SpanKind.CLIENT,
            attributes={
                "http.request.method": "GET",
                "server.address": url.host,
                "url.path": self._redact(path),
                "url.query": self._redact(query),
                "rest_gauntlet.run": str(self._key),
            },
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            started = self._charge(+1)
            try:
                response = await self._client.get(url)
                outcome = GatewayOutcome.RESPONSE
                return response
            except httpx2.RequestError as error:
                outcome = GatewayOutcome.TRANSPORT_ERROR
                detail = f"{type(error).__name__}: {error}"
                raise TargetRequestFailed("the connection to the API failed") from None
            except asyncio.CancelledError:
                if deadline.expired() and not self._stopped:
                    outcome = GatewayOutcome.TIMEOUT
                elif self._exhausted is not None:
                    detail = f"run limit exhausted: {self._exhausted}"
                raise
            finally:
                seconds = self._charge(-1) - started
                event = self._log(
                    outcome, "GET", path, query, started_at, seconds, response, detail
                )
                span.set_attribute("rest_gauntlet.outcome", outcome.value)
                if event.status_code is not None and event.body_bytes is not None:
                    span.set_attribute("http.response.status_code", event.status_code)
                    span.set_attribute("http.response.body.size", event.body_bytes)
                    span.set_attribute("rest_gauntlet.truncated", event.truncated)
                if response is None or response.is_error:
                    span.set_attribute("error.type", str(event.status_code or outcome.value))
                    span.set_status(Status(StatusCode.ERROR))

    # Results

    def _result(self, response: httpx2.Response) -> GatewayResponse:
        text = self._redact(response.text)
        truncated = self._too_long(text)
        return GatewayResponse(
            status_code=response.status_code,
            content_type="application/json" if truncated else response.headers.get("content-type"),
            text=text if self._cap is None else shorten(text, self._cap),
            truncated=truncated,
            body_bytes=len(response.content),
        )

    def _too_long(self, text: str) -> bool:
        return self._cap is not None and len(text) > self._cap

    def _log(
        self,
        outcome: GatewayOutcome,
        method: str,
        path: str,
        query: str,
        started_at: datetime,
        seconds: float,
        response: httpx2.Response | None = None,
        detail: str | None = None,
    ) -> GatewayEvent:
        event = GatewayEvent(
            outcome=outcome,
            method=method,
            path=self._redact(path),
            query=self._redact(query),
            started_at=started_at,
            seconds=seconds,
            status_code=response.status_code if response is not None else None,
            body_bytes=len(response.content) if response is not None else None,
            truncated=response is not None and self._too_long(self._redact(response.text)),
            detail=self._redact(detail) if detail else None,
        )
        self._events.append(event)
        return event

    def _redact(self, text: str) -> str:
        return text.replace(self._token.get_secret_value(), "[redacted]")


def http_gateway_factory(
    *,
    origin: str,
    token: SecretStr,
    limits: Limits,
    transport: httpx2.AsyncBaseTransport | None = None,
    tracer_provider: TracerProvider | None = None,
) -> GatewayFactory:
    """Gateways for one InvenTree server.

    `token` is an InvenTree API token for the read-only user. `transport` is for tests.
    Without `tracer_provider`, spans go to the global one.
    """
    if not token.get_secret_value():
        raise ValueError("token is empty")
    scope = Scope(origin)
    whole_scope = Scope(origin, elsewhere=NOT_ENABLED)
    tracer = trace.get_tracer("rest_gauntlet.gateway", tracer_provider=tracer_provider)

    @asynccontextmanager
    async def open_gateway(key: RunKey) -> AsyncIterator[HttpGateway]:
        # trust_env is off so that proxy settings and .netrc cannot change the route or the
        # credentials. The gateway applies its own time limit to the whole request.
        async with httpx2.AsyncClient(
            headers={
                "Accept": "application/json",
                "Authorization": f"Token {token.get_secret_value()}",
            },
            timeout=None,
            limits=_CONNECTIONS,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        ) as client:
            gateway = HttpGateway(
                client=client,
                scope=whole_scope if key.strategy in WHOLE_DOCUMENT else scope,
                limits=limits,
                token=token,
                tracer=tracer,
                key=key,
            )
            try:
                yield gateway
            finally:
                await gateway.close()

    return open_gateway
