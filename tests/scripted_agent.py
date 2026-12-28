"""Runs a schedule through the real run loop, with a scripted agent in place of a paid model.

The agent speaks Anthropic's wire format, so the provider route, usage mapping, prices and spend
journal are the real ones. It makes a case's reference requests in order, then works its answer
out from what the API returned.
"""

import json
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
from runner.helpers import HAIKU, KEYS, LIMITS, PRICES, anthropic_reply

from rest_gauntlet.contracts import (
    Case,
    CaseKey,
    GatewayFactory,
    Limits,
    ReducedSpec,
    RunRecord,
    StrategyId,
)
from rest_gauntlet.runner import (
    BenchmarkRunLoop,
    Manifest,
    ProviderModels,
    RunStore,
    StopReason,
    build_schedule,
    execute,
)
from rest_gauntlet.stubs import StubStrategy

type Solve = Callable[[list[Any]], Any]
"""Takes each response body, parsed. Returns the final answer object."""

USAGE = {
    "input_tokens": 100,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 2000,
    "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0},
    "output_tokens": 50,
}


def answered(value: Any) -> dict[str, Any]:
    return {"status": "answered", "value": value}


class ScriptedAgent:
    """`down` holds the cases the provider fails for. `slips` holds bad replies, each used once."""

    def __init__(
        self, cases: Sequence[Case], keys: Sequence[CaseKey], solve: dict[str, Solve]
    ) -> None:
        self.down: set[str] = set()
        self.slips: dict[str, str] = {}
        self._cases = cases
        self._routes = {key.case_id: key.reference_requests for key in keys}
        self._solve = solve

    def reply(self, request: httpx2.Request) -> httpx2.Response:
        messages = json.loads(request.content)["messages"]
        opening = "".join(block["text"] for block in messages[0]["content"])
        (case,) = [case for case in self._cases if case.question in opening]
        if case.id in self.down:
            return httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded"}})
        bodies = [_body(block) for m in messages for block in m["content"] if _is_result(block)]
        route = self._routes[case.id]
        if len(bodies) < len(route):
            step = route[len(bodies)]
            call = {"path": step.path, "query": step.query}
            name = f"toolu_{len(bodies)}"
            block = {"type": "tool_use", "id": name, "name": "api_get", "input": call}
        else:
            text = self.slips.pop(case.id, None) or json.dumps(self._solve[case.id](bodies))
            block = {"type": "text", "text": text}
        return anthropic_reply(block, usage=USAGE)


def _is_result(block: Any) -> bool:
    return isinstance(block, dict) and block["type"] == "tool_result"


def _body(block: dict[str, Any]) -> Any:
    content = block["content"]
    text = content if isinstance(content, str) else "".join(part["text"] for part in content)
    result = json.loads(text)
    assert result["status"] == 200
    assert "truncated" not in result
    return json.loads(result["body"])


async def run_schedule(
    directory: Path,
    agent: ScriptedAgent,
    cases: Sequence[Case],
    *,
    gateways: GatewayFactory,
    spec: ReducedSpec,
    limits: Limits = LIMITS,
    attempts: int = 1,
    replace_outages: bool = False,
) -> tuple[StopReason, list[RunRecord]]:
    """Creates or resumes the schedule in `directory`. Returns every record stored so far."""
    schedule = build_schedule(
        case_ids=[case.id for case in cases],
        strategies=[StrategyId.A],
        models=[HAIKU.key],
        attempts=attempts,
        seed=1,
    )
    inputs = {"limits": limits.digest(), "spec": spec.sha256}
    manifest = Manifest(seed=1, inputs=inputs, schedule=schedule)
    transport = httpx2.MockTransport(agent.reply)
    with RunStore.open(directory, manifest) as store:
        ledger = store.ledger(Decimal(1))
        async with ProviderModels(transport=transport, environ=KEYS) as models:
            loop = BenchmarkRunLoop(
                models=models,
                gateways=gateways,
                spec=spec,
                limits=limits,
                prices=PRICES,
                ledger=ledger,
            )
            reason = await execute(
                store,
                loop,
                cases={case.id: case for case in cases},
                strategies={StrategyId.A: StubStrategy()},
                models={HAIKU.key: HAIKU},
                concurrency=2,
                ledger=ledger,
                replace_outages=replace_outages,
            )
        return reason, list(store.records)
