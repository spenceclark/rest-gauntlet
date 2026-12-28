from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol

from pydantic_ai.toolsets import AbstractToolset

from .gateway import ApiGateway
from .ids import StrategyId
from .spec import ReducedSpec


@dataclass(frozen=True)
class StrategyContext:
    gateway: ApiGateway
    spec: ReducedSpec


@dataclass(frozen=True)
class StrategyBundle:
    """What one strategy adds to the shared loop.

    `instructions` goes before the question and must be byte-identical across runs, so
    provider prompt caching can reuse it.
    """

    instructions: str
    toolsets: tuple[AbstractToolset[None], ...]


class Strategy(Protocol):
    """An adapter only: no calculations, automatic pagination, joins or query-specific tools."""

    @property
    def id(self) -> StrategyId: ...

    def open(self, context: StrategyContext) -> AbstractAsyncContextManager[StrategyBundle]:
        """Open for one run. Start and stop any per-run resource here."""
        ...
