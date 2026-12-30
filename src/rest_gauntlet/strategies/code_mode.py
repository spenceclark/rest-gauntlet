"""Strategy F: Cloudflare's OpenAPI Code Mode, in a local Worker.

The model writes JavaScript for two tools, `search` and `execute`. Cloudflare's package defines
both and runs the code in a sandbox with no network access. The only way out is
`codemode.request()`, which goes from the sandbox to the Worker, then to a small server here,
then through the run's gateway:

    model -> MCP -> Worker -> sandbox -> Worker -> GatewayServer -> ApiGateway

Each run starts its own Worker process, because a script that never yields blocks the whole
process. Build the Worker first: `npm ci` and `npm run build` in `worker/`.
"""

import asyncio
import contextlib
import hashlib
import json
import os
import secrets
import socket
import tempfile
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from pydantic import BaseModel, ValidationError
from pydantic_ai import RunContext
from pydantic_ai.mcp import CallToolFunc, MCPToolset, ToolResult
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from rest_gauntlet.contracts import (
    ApiGateway,
    BudgetExceeded,
    ReducedSpec,
    RequestDenied,
    StrategyBundle,
    StrategyContext,
    StrategyId,
    TargetRequestFailed,
)
from rest_gauntlet.contracts.gateway import QueryScalar

WORKER = Path(__file__).parents[3] / "worker"

# Code Mode's own tool descriptions explain the interface.
INSTRUCTIONS = "Answer the question using the API."

LOOPBACK = "127.0.0.1"
START_ATTEMPTS = 3


class CodeModeStrategy:
    id = StrategyId.F

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        workerd = built_workerd()
        token = secrets.token_urlsafe()
        server = GatewayServer(context.gateway, context.spec, token)
        async with server.serve() as gateway_port, _worker(workerd, gateway_port, token) as port:
            toolset = MCPToolset[None](
                f"http://{LOOPBACK}:{port}/mcp",
                id="codemode",
                headers={"Authorization": f"Bearer {token}"},
                process_tool_call=server.call_tool,
            )
            async with toolset:
                yield StrategyBundle(instructions=INSTRUCTIONS, toolsets=(toolset,))


def built_workerd() -> str:
    """The path of the Worker runtime. Raises if the Worker is not built or is out of date."""
    try:
        info = json.loads((WORKER / "dist" / "build.json").read_bytes())
    except FileNotFoundError:
        raise RuntimeError("build strategy F's Worker: npm ci, then npm run build") from None
    digest = hashlib.sha256(b"".join((WORKER / name).read_bytes() for name in info["inputs"]))
    if digest.hexdigest() != info["sha256"]:
        raise RuntimeError("strategy F's Worker has changed since it was built: npm run build")
    path = info["workerd"]
    assert isinstance(path, str)
    return path


class _ApiRequest(BaseModel):
    method: str
    path: str
    query: dict[str, QueryScalar | list[QueryScalar]] | None = None


class _Uvicorn(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        """Leaves Ctrl+C to the benchmark, which has many of these running at once."""
        yield


class GatewayServer:
    """Lets one run's Worker reach that run's gateway."""

    def __init__(self, gateway: ApiGateway, spec: ReducedSpec, token: str) -> None:
        self._gateway = gateway
        self._spec = spec
        self._token = token
        self._exhausted: BudgetExceeded | None = None
        self._stop = asyncio.Event()

    @asynccontextmanager
    async def serve(self) -> AsyncIterator[int]:
        """Yields the port. Leaving cancels requests in progress."""
        routes = [
            Route("/spec", self._send_spec, methods=["POST"]),
            Route("/request", self._send_request, methods=["POST"]),
        ]
        config = uvicorn.Config(
            Starlette(routes=routes),
            lifespan="off",
            log_config=None,
            log_level="critical",
            access_log=False,
            timeout_graceful_shutdown=0,
        )
        server = _Uvicorn(config)
        with socket.create_server((LOOPBACK, 0)) as listener:
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                yield listener.getsockname()[1]
            finally:
                server.should_exit = True
                await task

    async def call_tool(
        self, ctx: RunContext[Any], call: CallToolFunc, name: str, args: dict[str, Any]
    ) -> ToolResult:
        """Ends the run as soon as a limit is gone, even if the script catches the error."""
        result = asyncio.ensure_future(call(name, args))
        stop = asyncio.create_task(self._stop.wait())
        try:
            await asyncio.wait({result, stop}, return_when=asyncio.FIRST_COMPLETED)
            if self._exhausted is not None:
                raise self._exhausted
            return await result
        finally:
            for task in (result, stop):
                task.cancel()
            await asyncio.gather(result, stop, return_exceptions=True)

    def _allowed(self, request: Request) -> bool:
        sent = request.headers.get("authorization", "")
        return secrets.compare_digest(sent.encode(), f"Bearer {self._token}".encode())

    async def _send_spec(self, request: Request) -> Response:
        if not self._allowed(request):
            return PlainTextResponse("wrong run", 401)
        return Response(self._spec.compact_json, media_type="application/json")

    async def _send_request(self, request: Request) -> Response:
        """Any error text sent back here is thrown inside the script."""
        if not self._allowed(request):
            return PlainTextResponse("wrong run", 401)
        try:
            asked = _ApiRequest.model_validate_json(await request.body())
            response = await self._gateway.request(asked.method, asked.path, asked.query)
        except ValidationError as error:
            places = sorted({".".join(map(str, e["loc"][:2])) for e in error.errors()})
            return PlainTextResponse(f"invalid request options: {', '.join(places)}", 400)
        except (RequestDenied, TargetRequestFailed) as error:
            return PlainTextResponse(str(error), 400)
        except BudgetExceeded as error:
            self._exhausted = error
            self._stop.set()
            return PlainTextResponse(str(error), 400)
        result: dict[str, Any] = {"status": response.status_code, "body": response.text}
        if response.truncated:
            result["truncated"] = True
        return JSONResponse(result)


@asynccontextmanager
async def _worker(
    workerd: str, gateway_port: int, token: str, config: Path = WORKER / "config.capnp"
) -> AsyncIterator[int]:
    """Runs the Worker and yields its port."""
    # The process gets nothing else from our environment, which holds the providers' API keys.
    env = {"RUN_TOKEN": token}
    if root := os.environ.get("SYSTEMROOT"):
        env["SYSTEMROOT"] = root
    with tempfile.TemporaryFile() as log:
        for attempt in range(1, START_ATTEMPTS + 1):
            with socket.create_server((LOOPBACK, 0)) as unused:
                port = unused.getsockname()[1]
            process = await asyncio.create_subprocess_exec(
                *(workerd, "serve", "--experimental", str(config)),
                *("--socket-addr", f"http={LOOPBACK}:{port}"),
                *("--external-addr", f"gateway={LOOPBACK}:{gateway_port}"),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                env=env,
            )
            try:
                if await _listening(process, port):
                    yield port
                    return
            finally:
                if process.returncode is None:
                    process.kill()
                await process.wait()
            # Another program can take the port first, so try again with a new one.
            if attempt == START_ATTEMPTS:
                log.seek(0)
                raise RuntimeError(f"the Worker did not start: {log.read().decode()[-2000:]}")


async def _listening(process: asyncio.subprocess.Process, port: int) -> bool:
    """Waits for the Worker to accept connections. False if it exits instead."""
    while process.returncode is None:
        try:
            _, writer = await asyncio.open_connection(LOOPBACK, port)
        except OSError:
            await asyncio.sleep(0.02)
            continue
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
        return True
    return False
