"""The only way any strategy reaches InvenTree."""

from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pydantic import Field

from ._base import Contract
from .ids import RunKey

type QueryScalar = str | int | float | bool
type Query = Mapping[str, QueryScalar | Sequence[QueryScalar]]


class GatewayResponse(Contract):
    """Any HTTP response from the target, including 4xx and 5xx."""

    status_code: int
    content_type: str | None
    text: str = Field(description="Body after the shared response cap")
    truncated: bool
    body_bytes: int = Field(ge=0, description="Size before truncation")


class GatewayOutcome(StrEnum):
    RESPONSE = "response"
    DENIED = "denied"
    TIMEOUT = "timeout"
    TRANSPORT_ERROR = "transport_error"
    CANCELLED = "cancelled"


class GatewayEvent(Contract):
    """One attempt. Denied attempts are logged but were never sent."""

    outcome: GatewayOutcome
    method: str
    path: str
    query: str
    started_at: datetime
    seconds: float = Field(ge=0)
    status_code: int | None = None
    body_bytes: int | None = None
    truncated: bool = False
    detail: str | None = None


class RequestDenied(Exception):
    """Outside the allowed origin, method or paths. The agent may try something else."""


class TargetRequestFailed(Exception):
    """A single request timed out or lost its connection. The agent may retry."""


class ApiGateway(Protocol):
    """Scoped to one run. Safe for concurrent calls.

    Both methods raise RequestDenied or TargetRequestFailed, which adapters turn into a tool
    error, or BudgetExceeded, which adapters must let through.
    """

    async def get(self, path: str, query: Query | None = None) -> GatewayResponse: ...

    async def request(self, method: str, path: str, query: Query | None = None) -> GatewayResponse:
        """For callers that choose the method. Anything but GET is denied and logged."""
        ...

    @property
    def events(self) -> Sequence[GatewayEvent]: ...


class GatewayFactory(Protocol):
    """Opens a gateway with fresh limits. Leaving the context cancels outstanding work."""

    def __call__(self, key: RunKey) -> AbstractAsyncContextManager[ApiGateway]: ...
