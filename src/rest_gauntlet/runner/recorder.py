"""Counts, retries and records every model request of one run.

`RecordingTransport` sits below the provider SDK, so it sees each real HTTP exchange and the
usage exactly as sent. `RecordedModel` sits above it and owns the limits and the retries.
"""

import asyncio
import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx2
from pydantic_ai.exceptions import ModelEmptyResponseError, ModelHTTPError, ModelQuotaExceededError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings

from rest_gauntlet.contracts import (
    BudgetExceeded,
    LimitName,
    Limits,
    ModelConfig,
    Route,
    UsageRecord,
)

from .pace import TokenPacer
from .pricing import Price, cost_bound, estimated_cost, worst_case
from .spend import SpendCeilingReached, SpendLedger
from .usage import map_usage

_SECRET = re.compile(r"\b(?:sk-[\w*-]{4,}|Bearer\s+\S+)", re.IGNORECASE)
# After a lost connection.
_RETRY_SECONDS = 1.0
# After a 429 or 5xx that does not say how long to wait. In the pilot on 150 operations, 5 of 11
# retries after one second were refused too.
_PROVIDER_RETRY_SECONDS = 20.0
# A provider that asks for a longer wait is an outage.
_MAX_RETRY_SECONDS = 60.0
_ERROR_CHARS = 500
# Fewer than any text or JSON here has, so that a paced request is not underestimated.
_CHARS_PER_TOKEN = 3
# Per run, and apart from Limits.provider_retries: a lost connection says nothing about the provider
# or the model.
_TRANSPORT_RETRIES = 1
# The connection broke. Time-outs, bad proxies and our own protocol mistakes are not here.
_LOST_CONNECTION = (httpx2.NetworkError, httpx2.RemoteProtocolError)


def redact(text: str) -> str:
    for route in Route:
        if key := os.environ.get(route.api_key_env, "").strip():
            text = text.replace(key, "[redacted]")
    return _SECRET.sub("[redacted]", text)


def describe(error: BaseException) -> str:
    return redact(f"{type(error).__name__}: {error}")[:_ERROR_CHARS]


class RunRecorder:
    """The state of one run that must survive however the run ends."""

    def __init__(
        self,
        *,
        run: str,
        model: ModelConfig,
        limits: Limits,
        price: Price | None = None,
        ledger: SpendLedger | None = None,
        pacer: TokenPacer | None = None,
        counted: tuple[bytes, int] | None = None,
    ) -> None:
        """`counted` is text that may be in a request, as sent, and at least its token count."""
        self.run = run
        self.model = model
        self.price = price
        self.ledger = ledger
        self.pacer = pacer
        self.counted = counted
        self.paced_seconds = 0.0
        self.usage: list[UsageRecord] = []
        self.tool_calls: list[ToolCallPart] = []
        self.spend_stop: SpendCeilingReached | None = None
        self.lost_connection = False
        self.clock: asyncio.Timeout | None = None
        """The run's time limit, once it has started."""
        self._limits = limits
        self._requests = 0
        self._retries = 0
        self._transport_retries = 0

    def count_request(self) -> None:
        if self._requests >= self._limits.model_requests:
            raise BudgetExceeded(LimitName.MODEL_REQUESTS)
        self._requests += 1
        self.lost_connection = False

    def count_tool_calls(self, response: ModelResponse) -> None:
        """A batch that passes the limit ends the run before any of it executes."""
        self.tool_calls += [part for part in response.parts if isinstance(part, ToolCallPart)]
        if len(self.tool_calls) > self._limits.tool_calls:
            raise BudgetExceeded(LimitName.TOOL_CALLS)

    def take_retry(self, error: Exception) -> bool:
        """One retry per run, for a 429 or 5xx that waiting could fix."""
        if (
            not isinstance(error, ModelHTTPError)
            or isinstance(error, ModelQuotaExceededError)
            or not (error.status_code == 429 or error.status_code >= 500)
            or error.provider_retry_hint is False
            or (error.retry_after or 0) > _MAX_RETRY_SECONDS
            or self._retries >= self._limits.provider_retries
        ):
            return False
        self._retries += 1
        return True

    def size(self, body: bytes) -> tuple[int, int]:
        """Bytes of the body that nobody has counted, and the tokens of the part that was."""
        if self.counted and self.counted[0] in body:
            return len(body) - len(self.counted[0]), self.counted[1]
        return len(body), 0

    async def pace(self, body: bytes, max_tokens: int) -> None:
        """Waits with the run's clock stopped, for room under the provider's token limit."""
        if self.pacer is None:
            return
        uncounted, tokens = self.size(body)
        seconds = self.pacer.take(tokens + uncounted // _CHARS_PER_TOKEN + max_tokens)
        if seconds:
            await self.wait_for_provider(seconds)
            # Before a retry, the wait is part of the gap that `run_seconds` leaves out already.
            if not (self.usage and self.usage[-1].error):
                self.paced_seconds += seconds

    async def wait_for_provider(self, seconds: float) -> None:
        """Waits with the run's clock stopped, since a busy provider says nothing about the run.

        The usage records show the wait, as the gap after the failed request.
        """
        clock, now = self.clock, asyncio.get_running_loop().time
        deadline = None if clock is None or clock.expired() else clock.when()
        if clock is None or deadline is None:
            await asyncio.sleep(seconds)
            return
        left = deadline - now()
        clock.reschedule(None)
        await asyncio.sleep(seconds)
        clock.reschedule(now() + left)

    def take_transport_retry(self) -> bool:
        """One retry per run, if the last request lost its connection.

        With no model request left there is no retry, so the run is an outage and not a model that
        ran out.
        """
        if (
            not self.lost_connection
            or self._transport_retries >= _TRANSPORT_RETRIES
            or self._requests >= self._limits.model_requests
        ):
            return False
        self._transport_retries += 1
        return True

    def add_usage(self, *, started_at: datetime, **fields: Any) -> UsageRecord:
        fields.setdefault("model_id", self.model.model_id)
        record = UsageRecord(
            route=self.model.route, started_at=started_at, finished_at=datetime.now(UTC), **fields
        )
        self.usage.append(record)
        return record


class RecordedModel(WrapperModel):
    def __init__(self, wrapped: Model, recorder: RunRecorder) -> None:
        super().__init__(wrapped)
        self._recorder = recorder

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        recorder = self._recorder
        while True:
            recorder.count_request()
            seen, started = len(recorder.usage), datetime.now(UTC)
            problem: str | None = "cancelled"
            try:
                response = await self.wrapped.request(
                    messages, model_settings, model_request_parameters
                )
                problem = None
            except Exception as error:
                problem = describe(error)
                if recorder.spend_stop:
                    raise SpendCeilingReached(str(recorder.spend_stop)) from error
                if recorder.take_transport_retry():
                    wait = asyncio.sleep(_RETRY_SECONDS)
                elif recorder.take_retry(error):
                    asked: float | None = error.retry_after  # type: ignore[attr-defined]
                    wait = recorder.wait_for_provider(
                        _PROVIDER_RETRY_SECONDS if asked is None else asked
                    )
                else:
                    raise
            else:
                recorder.count_tool_calls(response)
                if response.finish_reason == "error" and not (response.text or response.tool_calls):
                    raise ModelEmptyResponseError(self.model_name, "the provider ended in an error")
                return response
            finally:
                # Models without HTTP, and failures before anything was sent.
                if len(recorder.usage) == seen and not recorder.spend_stop:
                    recorder.add_usage(started_at=started, error=problem)
            await wait


class RecordingTransport(httpx2.AsyncBaseTransport):
    """Reserves spend, sends, and turns the exchange into a UsageRecord.

    `inner` is shared between runs to reuse connections, so closing this does not close it.
    """

    def __init__(
        self, inner: httpx2.AsyncBaseTransport, recorder: RunRecorder, max_tokens: int
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._max_tokens = max_tokens

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        settle = self._reserve(body)
        try:
            await self._recorder.pace(body, self._max_tokens)
        except BaseException:
            settle(Decimal(0), "not_sent")
            raise
        started = datetime.now(UTC)
        status: int | None = None
        try:
            response = await self._inner.handle_async_request(request)
            status = response.status_code
            await response.aread()
        except BaseException as error:
            detail = describe(error)
            if status is not None:
                detail = f"HTTP {status}, response not read. {detail}"
            self._recorder.add_usage(started_at=started, error=detail)
            # The SDK wraps this error too, so RecordedModel reads the flag.
            self._recorder.lost_connection = isinstance(error, _LOST_CONNECTION)
            settle(None, "worst_case")
            raise
        self._record(response, started, settle)
        return response

    def _reserve(self, body: bytes) -> Callable[[Decimal | None, str], None]:
        recorder = self._recorder
        if recorder.ledger is None or recorder.price is None:  # Only ever both or neither.
            return lambda amount, basis: None
        uncounted, tokens = recorder.size(body)
        bound = worst_case(
            recorder.price,
            body_bytes=uncounted,
            max_tokens=self._max_tokens,
            counted_tokens=tokens,
        )
        try:
            request = recorder.ledger.reserve(recorder.run, bound)
        except SpendCeilingReached as stop:
            # The SDK wraps whatever is raised here, so RecordedModel reads it from the recorder.
            recorder.spend_stop = stop
            raise
        ledger = recorder.ledger
        return lambda amount, basis: ledger.settle(request, amount, basis)

    def _record(
        self,
        response: httpx2.Response,
        started: datetime,
        settle: Callable[[Decimal | None, str], None],
    ) -> None:
        recorder, model = self._recorder, self._recorder.model
        body = _json_object(response.content)
        usage = body.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        cost = _provider_cost(response.content) if model.route is Route.OPENROUTER else None
        returned = body.get("model")
        upstream = body.get("provider")
        record = recorder.add_usage(
            started_at=started,
            model_id=returned if isinstance(returned, str) else model.model_id,
            upstream=upstream if isinstance(upstream, str) else model.upstream,
            request_id=_request_id(response, body, model.route),
            error=_error(response, body),
            provider_cost=cost,
            provider_cost_currency=None if cost is None else "USD",
            native=usage,
            **map_usage(model.route, model.family, usage),
        )
        if cost is not None:
            settle(cost, "provider")
        elif response.is_error and not usage:
            settle(Decimal(0), "rejected")
        else:
            price = recorder.price
            estimate = estimated_cost(record, price) if price else None
            if price and estimate is None:
                settle(cost_bound(record, price), "upper_bound")
            else:
                settle(estimate, "estimated")


def _json_object(content: bytes, **options: Any) -> dict[str, Any]:
    try:
        value = json.loads(content, **options)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _provider_cost(content: bytes) -> Decimal | None:
    """OpenRouter's charge in USD, plus the upstream's own bill when using that provider's key."""
    usage = _json_object(content, parse_float=Decimal).get("usage")
    if not isinstance(usage, dict):
        return None
    cost = _amount(usage.get("cost"))
    if cost is None or not usage.get("is_byok"):
        return cost
    details = usage.get("cost_details")
    upstream = (
        _amount(details.get("upstream_inference_cost")) if isinstance(details, dict) else None
    )
    return None if upstream is None else cost + upstream


def _amount(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | Decimal) or value < 0:
        return None
    return Decimal(value)


def _request_id(response: httpx2.Response, body: dict[str, Any], route: Route) -> str | None:
    if route is Route.OPENROUTER:
        # The generation ID, which OpenRouter's billing records use.
        generation = body.get("id")
        return generation if isinstance(generation, str) else None
    headers = response.headers
    return headers.get("request-id") or headers.get("x-request-id")


def _error(response: httpx2.Response, body: dict[str, Any]) -> str | None:
    """OpenRouter can also report an error inside a 200 response."""
    error = body.get("error")
    if not response.is_error and not error:
        return None
    message = error.get("message") if isinstance(error, dict) else error
    return redact(f"HTTP {response.status_code}: {message or 'no message'}")[:_ERROR_CHARS]
