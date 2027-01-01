"""Puts one profile's API contract in front of one copy of the fixture.

The facade is a transport inside the gateway's HTTP client, so a run has one request path:

    strategy -> gateway (scope, limits, response cap) -> facade (translate) -> one upstream GET

It is in the same process on purpose. The gateway's time limit and cancellation then cover the
upstream request and both translations, and the gateway keeps one fixed origin for all four
profiles, so no port or address in a response shows which one is running.
"""

import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime

import httpx2
from pydantic import SecretStr

from rest_gauntlet.benchmark.setup import ORIGIN
from rest_gauntlet.contracts import ApiGateway, GatewayFactory, Limits, RunKey
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.gateway.scope import Scope

from .contract import InvalidRequest, Translator, load_translator
from .fixture import COPIES, api_token
from .profiles import Profile

# Part 1's address, whichever copy is behind it. Every profile shows the same one.
PUBLIC_ORIGIN = ORIGIN
# The gateway needs a token to start. The facade sends its own, so this one is never used.
_PLACEHOLDER = SecretStr("rest-gauntlet-facade-placeholder")
# As in the gateway: InvenTree closes a connection after 2 idle seconds.
_CONNECTIONS = httpx2.Limits(
    max_connections=100, max_keepalive_connections=20, keepalive_expiry=1.0
)


class FacadeFault(httpx2.TransportError):
    """A mistake in the facade, not in the request. The gateway records it as a transport error.

    No scored run may have one, so check the traces for `fault` before using any results.
    """


class FacadeTrace(Contract):
    """One request, for private review. Never send it to a model."""

    key: RunKey
    profile: Profile
    started_at: datetime
    path: str
    query: str
    upstream_path: str | None = None
    upstream_query: str | None = None
    status_code: int | None = None
    upstream_bytes: int | None = None
    public_bytes: int | None = None
    upstream_seconds: float | None = None
    seconds: float
    applied: tuple[str, ...] = ()
    fault: str | None = None


class Facade(httpx2.AsyncBaseTransport):
    def __init__(
        self,
        *,
        profile: Profile,
        key: RunKey,
        translator: Translator,
        upstream_origin: str,
        token: SecretStr,
        transport: httpx2.AsyncBaseTransport | None = None,
        trace: Callable[[FacadeTrace], None] | None = None,
    ) -> None:
        self._profile = profile
        self._key = key
        self._translator = translator
        self._origin = upstream_origin
        self._scope = Scope(PUBLIC_ORIGIN)
        self._trace = trace
        self._client = httpx2.AsyncClient(
            headers={
                "Accept": "application/json",
                "Authorization": f"Token {token.get_secret_value()}",
            },
            timeout=None,
            limits=_CONNECTIONS,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        seen = _Seen(request.url)
        try:
            return await self._handle(request, seen)
        except FacadeFault as fault:
            seen.fault = str(fault)
            raise
        finally:
            if self._trace:
                self._trace(seen.finish(self._key, self._profile))

    async def _handle(self, request: httpx2.Request, seen: _Seen) -> httpx2.Response:
        path, params = seen.path, request.url.params
        # The gateway has checked this already. Checked again so that the facade is safe alone.
        self._check("public", request.method, path, params)
        try:
            upstream = self._translator.request(path, params)
        except InvalidRequest as invalid:
            return self._respond(request, seen, invalid.status_code, invalid.body)
        except Exception as error:
            raise FacadeFault(f"request translation failed: {error!r}") from error
        self._check("upstream", "GET", upstream.path, upstream.params)
        seen.upstream_path, seen.upstream_query = upstream.path, str(upstream.params)
        seen.applied = upstream.applied

        url = httpx2.URL(self._origin).copy_with(path=upstream.path, params=upstream.params)
        started = time.perf_counter()
        response = await self._client.get(url)
        seen.upstream_seconds = time.perf_counter() - started
        seen.upstream_bytes = len(response.content)
        if response.has_redirect_location:
            return self._redirect(request, seen, response)
        try:
            body = self._translator.body(
                path,
                params,
                response.status_code,
                response.text.replace(self._origin, PUBLIC_ORIGIN),
            )
        except Exception as error:
            raise FacadeFault(f"response translation failed: {error!r}") from error
        seen.applied = tuple(dict.fromkeys((*seen.applied, *body.applied)))
        content_type = response.headers.get("content-type")
        return self._respond(request, seen, response.status_code, body.text, content_type)

    def _check(self, side: str, method: str, path: str, params: httpx2.QueryParams) -> None:
        if reason := self._scope.refusal(method, path) or self._scope.query_refusal(params):
            raise FacadeFault(f"{side} request refused: {reason}")

    def _redirect(
        self, request: httpx2.Request, seen: _Seen, response: httpx2.Response
    ) -> httpx2.Response:
        """InvenTree redirects only to add a final slash. Says so about the public request."""
        target = httpx2.URL(self._origin).join(response.headers["location"])
        if seen.path.endswith("/") or target.path != f"{seen.upstream_path}/":
            raise FacadeFault("the API redirected somewhere unexpected")
        seen.status_code = response.status_code
        location = str(request.url.copy_with(path=f"{seen.path}/"))
        return httpx2.Response(
            response.status_code, headers={"location": location}, request=request
        )

    def _respond(
        self,
        request: httpx2.Request,
        seen: _Seen,
        status_code: int,
        text: str,
        content_type: str | None = "application/json",
    ) -> httpx2.Response:
        content = text.encode()
        seen.status_code, seen.public_bytes = status_code, len(content)
        headers = {"content-type": content_type} if content_type else {}
        return httpx2.Response(status_code, headers=headers, content=content, request=request)


class _Seen:
    """What is known about one request so far, so that a cancelled one is traced too."""

    def __init__(self, url: httpx2.URL) -> None:
        self.started_at = datetime.now(UTC)
        self.started = time.perf_counter()
        self.path = url.raw_path.decode("ascii").partition("?")[0]
        self.query = url.query.decode("ascii")
        self.upstream_path: str | None = None
        self.upstream_query: str | None = None
        self.status_code: int | None = None
        self.upstream_bytes: int | None = None
        self.public_bytes: int | None = None
        self.upstream_seconds: float | None = None
        self.applied: tuple[str, ...] = ()
        self.fault: str | None = None

    def finish(self, key: RunKey, profile: Profile) -> FacadeTrace:
        return FacadeTrace(
            key=key,
            profile=profile,
            started_at=self.started_at,
            path=self.path,
            query=self.query,
            upstream_path=self.upstream_path,
            upstream_query=self.upstream_query,
            status_code=self.status_code,
            upstream_bytes=self.upstream_bytes,
            public_bytes=self.public_bytes,
            upstream_seconds=self.upstream_seconds,
            seconds=time.perf_counter() - self.started,
            applied=self.applied,
            fault=self.fault,
        )


def profile_gateways(
    profile: Profile,
    limits: Limits,
    *,
    trace: Callable[[FacadeTrace], None] | None = None,
    upstream: str | None = None,
    token: SecretStr | None = None,
    translator: Translator | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> GatewayFactory:
    """Part 1's gateway with this profile's facade behind it. Bound to the profile for good.

    Everything after `trace` is for tests.
    """
    copy = COPIES[profile.records]
    upstream = upstream or copy.origin
    token = token or api_token(copy)
    translator = translator or load_translator(profile.contract)

    @asynccontextmanager
    async def open_gateway(key: RunKey) -> AsyncIterator[ApiGateway]:
        facade = Facade(
            profile=profile,
            key=key,
            translator=translator,
            upstream_origin=upstream,
            token=token,
            transport=transport,
            trace=trace,
        )
        # Closing the gateway closes its client, which closes the facade.
        gateways = http_gateway_factory(
            origin=PUBLIC_ORIGIN, token=_PLACEHOLDER, limits=limits, transport=facade
        )
        gateway: AbstractAsyncContextManager[ApiGateway] = gateways(key)
        async with gateway as opened:
            yield opened

    return open_gateway
