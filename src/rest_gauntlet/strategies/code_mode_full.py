"""Strategy F2: Code Mode whose scripts read whole API responses. Exploratory.

It differs from strategy F in three ways, and uses the same Worker build:

- The gateway does not shorten the responses of its runs. See `gateway/http.py`.
- The `execute` description leaves out the sentence about shortened responses, which would be
  untrue.
- An error message is cut at the cap. Cloudflare's package cuts results but not errors, and here
  one script error could hold a whole response.

See docs/code-mode-full-responses.md.
"""

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.mcp import CallToolFunc, MCPToolset, ToolResult
from pydantic_ai.tools import ToolDefinition

from rest_gauntlet.contracts import StrategyBundle, StrategyContext, StrategyId

from .code_mode import INSTRUCTIONS, LOOPBACK, GatewayServer, _worker, built_workerd

# The same as Cloudflare's cap on results, and as `response_chars`.
MODEL_CHARS = 24_000

UNTRUE = (
    " If the response was too long, truncated is true and body has only part of it, with a "
    "response_incomplete message that says what is missing."
)


class FullResponseCodeMode:
    id = StrategyId.F2

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        workerd = built_workerd()
        token = secrets.token_urlsafe()
        server = GatewayServer(context.gateway, context.spec, token)

        async def call_tool(
            ctx: RunContext[Any], call: CallToolFunc, name: str, args: dict[str, Any]
        ) -> ToolResult:
            try:
                return await server.call_tool(ctx, call, name, args)
            except ModelRetry as error:
                raise ModelRetry(error.message[:MODEL_CHARS]) from None

        async with server.serve() as gateway_port, _worker(workerd, gateway_port, token) as port:
            toolset = MCPToolset[None](
                f"http://{LOOPBACK}:{port}/mcp",
                id="codemode",
                headers={"Authorization": f"Bearer {token}"},
                process_tool_call=call_tool,
            )
            async with toolset:
                yield StrategyBundle(
                    instructions=INSTRUCTIONS, toolsets=(toolset.prepared(_describe),)
                )


async def _describe(ctx: RunContext[None], tools: list[ToolDefinition]) -> list[ToolDefinition]:
    changed = [
        replace(tool, description=tool.description.replace(UNTRUE, ""))
        if tool.description and UNTRUE in tool.description
        else tool
        for tool in tools
    ]
    if [new.name for new, old in zip(changed, tools, strict=True) if new is not old] != ["execute"]:
        raise RuntimeError("the text about shortened responses has moved or changed")
    return changed
