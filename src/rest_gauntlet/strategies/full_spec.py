"""Strategy A: the whole reduced specification in the prompt, plus the generic GET tool."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from rest_gauntlet.contracts import StrategyBundle, StrategyContext, StrategyId

from .get_tool import get_toolset

INTRODUCTION = """\
Answer the question using the API.
Send requests with the api_get tool. This OpenAPI document describes every available endpoint:
"""


class FullSpecStrategy:
    id = StrategyId.A

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        yield StrategyBundle(
            instructions=INTRODUCTION + context.spec.compact_json,
            toolsets=(get_toolset(context.gateway),),
        )
