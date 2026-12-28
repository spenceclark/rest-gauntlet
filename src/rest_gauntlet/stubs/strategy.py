from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from rest_gauntlet.contracts import StrategyBundle, StrategyContext, StrategyId
from rest_gauntlet.strategies.get_tool import get_toolset


class StubStrategy:
    """The smallest valid strategy. It borrows ID A but is not the real strategy A."""

    id = StrategyId.A

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        paths = "\n".join(op.path for op in context.spec.operations)
        yield StrategyBundle(
            instructions=f"Answer the question using the API. Paths:\n{paths}",
            toolsets=(get_toolset(context.gateway),),
        )
