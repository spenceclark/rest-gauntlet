"""Two exploratory strategies that get the whole API document, for one head-to-head.

- A-ALL is strategy A with the whole document. Nothing else differs, and the GET tool's responses
  are still shortened.
- F-ALL is strategy F2 with the whole document, and with no cap on what a script returns to the
  model or on a script's error message.

The gateway allows the same 150 reads as ever. See docs/full-spec-head-to-head.md.
"""

import secrets
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from pydantic_ai.mcp import MCPToolset

from rest_gauntlet.contracts import (
    ALLOWED_PATHS,
    ReducedSpec,
    StrategyBundle,
    StrategyContext,
    StrategyId,
)

from .code_mode import INSTRUCTIONS, LOOPBACK, WORKER, GatewayServer, _worker, built_workerd
from .code_mode_full import _describe
from .full_spec import FullSpecStrategy

# Cloudflare's package has no option for its cap on results, so the built Worker is changed here.
_CAP = "var MAX_RESPONSE_CHARS = 24e3;"
_NO_CAP = "var MAX_RESPONSE_CHARS = Infinity;"
_BUNDLE = 'embed "dist/index.js"'


class WholeSpecStrategy(FullSpecStrategy):
    id = StrategyId.A_ALL

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        _check(context.spec)
        async with super().open(context) as bundle:
            yield bundle


class WholeSpecCodeMode:
    id = StrategyId.F_ALL

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        _check(context.spec)
        workerd = built_workerd()
        token = secrets.token_urlsafe()
        server = GatewayServer(context.gateway, context.spec, token)
        with tempfile.TemporaryDirectory() as folder:
            config = _uncapped_worker(Path(folder))
            async with (
                server.serve() as gateway_port,
                _worker(workerd, gateway_port, token, config) as port,
            ):
                toolset = MCPToolset[None](
                    f"http://{LOOPBACK}:{port}/mcp",
                    id="codemode",
                    headers={"Authorization": f"Bearer {token}"},
                    process_tool_call=server.call_tool,
                )
                async with toolset:
                    yield StrategyBundle(
                        instructions=INSTRUCTIONS, toolsets=(toolset.prepared(_describe),)
                    )


def _check(spec: ReducedSpec) -> None:
    if len(spec.operations) <= len(ALLOWED_PATHS):
        raise ValueError("this strategy needs the whole API document: --document whole")


def _uncapped_worker(folder: Path) -> Path:
    """Strategy F's built Worker, with one constant changed. Returns its config file."""
    script = (WORKER / "dist/index.js").read_text(encoding="utf-8")
    config = (WORKER / "config.capnp").read_text(encoding="utf-8")
    if script.count(_CAP) != 1 or config.count(_BUNDLE) != 1:
        raise RuntimeError("the cap on results has moved or changed")
    (folder / "index.js").write_text(script.replace(_CAP, _NO_CAP), encoding="utf-8")
    path = folder / "config.capnp"
    path.write_text(config.replace(_BUNDLE, 'embed "index.js"'), encoding="utf-8")
    return path
