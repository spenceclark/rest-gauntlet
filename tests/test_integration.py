"""The gateway, run loop, scheduler and evaluator together, over the stub API."""

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from runner.helpers import LIMITS
from scripted_agent import ScriptedAgent, answered, run_schedule

import rest_gauntlet.runner.recorder as recorder_module
from rest_gauntlet.contracts import (
    GatewayFactory,
    GatewayOutcome,
    LimitName,
    Limits,
    RunOutcome,
    RunRecord,
)
from rest_gauntlet.evaluation.__main__ import main
from rest_gauntlet.evaluation.cases import load_cases
from rest_gauntlet.evaluation.grading import Grade, Verdict
from rest_gauntlet.evaluation.keys import load_keys
from rest_gauntlet.gateway import Scope, http_gateway_factory
from rest_gauntlet.runner import StopReason
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.stubs import stub_api_transport, stub_spec
from rest_gauntlet.stubs.api import ORIGIN

DATA = Path(__file__).parent / "data"
CASES_PATH, KEYS_PATH = DATA / "example-cases.yaml", DATA / "example-keys.yaml"
CASES, KEYS = load_cases(CASES_PATH), load_keys(KEYS_PATH)
TOKEN = "inv-secret-token"


def ranking(bodies: list[Any]) -> Any:
    top = sorted(bodies[0]["results"], key=lambda row: (-row["quantity"], row["pk"]))[:2]
    return answered([{"stock_item_id": r["pk"], "quantity": str(r["quantity"])} for r in top])


def agent() -> ScriptedAgent:
    return ScriptedAgent(
        CASES,
        KEYS,
        {
            "example-count": lambda b: answered(int(sum(r["quantity"] for r in b[0]["results"]))),
            "example-ranking": ranking,
            "example-ambiguous": lambda _: {
                "status": "needs_clarification",
                "reason": "ambiguous_identifier",
            },
        },
    )


def gateways(
    limits: Limits = LIMITS, transport: httpx2.AsyncBaseTransport | None = None
) -> GatewayFactory:
    return http_gateway_factory(
        origin=ORIGIN,
        token=SecretStr(TOKEN),
        limits=limits,
        transport=transport or stub_api_transport(),
    )


def test_every_operation_is_within_the_gateway_scope() -> None:
    scope = Scope("http://127.0.0.1:8608")
    paths = [
        re.sub(r"\{\w+\}", "1", op.path.replace("{statusmodel}", "StockStatus"))
        for op in load_reduced_spec().operations
    ]
    assert len(set(paths)) == 150
    assert [(p, scope.refusal("GET", p)) for p in paths if scope.refusal("GET", p)] == []


async def test_stored_runs_regrade_with_a_replaced_outage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(recorder_module, "_RETRY_SECONDS", 0)
    monkeypatch.setattr(recorder_module, "_PROVIDER_RETRY_SECONDS", 0)
    runs = tmp_path / "runs"
    model = agent()
    model.down = {"example-ranking"}
    model.slips = {"example-count": json.dumps(answered(13)), "example-ambiguous": "not JSON"}

    async def go(replace_outages: bool = False) -> list[RunRecord]:
        reason, records = await run_schedule(
            runs,
            model,
            CASES,
            gateways=gateways(),
            spec=stub_spec(),
            replace_outages=replace_outages,
        )
        assert reason is StopReason.FINISHED
        return records

    first = {record.key.case_id: record for record in await go()}
    outage = first["example-ranking"]
    assert outage.outcome is RunOutcome.INFRASTRUCTURE_ERROR
    assert first["example-ambiguous"].format_repairs == 1
    model.down = set()
    *_, replacement = await go(replace_outages=True)
    assert replacement.replaces == outage.record_id
    assert len(await go()) == len(await go(replace_outages=True)) == 4

    out = tmp_path / "grades.jsonl"
    command = ["grade", str(runs / "records.jsonl"), "--out", str(out)]
    command += ["--cases", str(CASES_PATH), "--keys", str(KEYS_PATH)]
    assert main(command) == 0
    assert "1  replaced outages, not scored" in capsys.readouterr().out
    assert main([*command, "--verify"]) == 0
    grades = [Grade.model_validate_json(line) for line in out.read_text("utf-8").splitlines()]
    assert {(g.key.case_id, g.verdict, g.superseded_by) for g in grades} == {
        ("example-count", Verdict.WRONG_ANSWER, None),
        ("example-ambiguous", Verdict.CORRECT_ABSTENTION, None),
        ("example-ranking", Verdict.INFRASTRUCTURE_ERROR, replacement.record_id),
        ("example-ranking", Verdict.CORRECT_ANSWER, None),
    }
    assert TOKEN not in (runs / "records.jsonl").read_text("utf-8")


async def test_a_gateway_limit_ends_the_run_and_is_named(tmp_path: Path) -> None:
    limits = LIMITS.model_copy(update={"target_requests": 1})
    twice = [
        key.model_copy(update={"reference_requests": key.reference_requests * 2}) for key in KEYS
    ]
    _, records = await run_schedule(
        tmp_path,
        ScriptedAgent(CASES[:1], twice, {}),
        CASES[:1],
        gateways=gateways(limits),
        spec=stub_spec(),
        limits=limits,
    )
    (record,) = records
    assert record.outcome is RunOutcome.BUDGET_EXCEEDED
    assert record.exhausted_limit is LimitName.TARGET_REQUESTS
    assert [event.outcome for event in record.gateway_events] == [GatewayOutcome.RESPONSE]


async def test_the_run_time_limit_cancels_a_request_and_keeps_its_event(tmp_path: Path) -> None:
    async def hang(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(30)
        raise AssertionError

    limits = LIMITS.model_copy(update={"run_seconds": 1})
    _, records = await run_schedule(
        tmp_path,
        agent(),
        CASES[:1],
        gateways=gateways(limits, httpx2.MockTransport(hang)),
        spec=stub_spec(),
        limits=limits,
    )
    (record,) = records
    assert record.exhausted_limit is LimitName.RUN_SECONDS
    assert [event.outcome for event in record.gateway_events] == [GatewayOutcome.CANCELLED]
