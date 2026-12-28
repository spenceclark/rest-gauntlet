from pathlib import Path

import pytest
from pydantic_ai.messages import ToolCallPart

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    Category,
    GatewayOutcome,
    LimitName,
    Limits,
    RunLoop,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Split,
)
from rest_gauntlet.stubs import (
    STUB_MODEL,
    StubRunLoop,
    StubStrategy,
    scripted_model,
    stub_gateway_factory,
    stub_spec,
)

LIMITS = Limits.load(Path(__file__).parents[1] / "config/limits.toml")
CASE = Case(
    id="stub-001",
    split=Split.DEV,
    category=Category.AGGREGATION,
    template_id="stub",
    question="How many units of part W-1 are physically in stock?",
    answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
)
STOCK = ToolCallPart("api_get", {"path": "/api/stock/", "query": {"part": 1, "limit": 10}})
GOOD = '{"status": "answered", "value": 12}'


async def run(*turns: str | ToolCallPart, **changes: float) -> RunRecord:
    limits = LIMITS.model_copy(update=changes)
    loop: RunLoop = StubRunLoop(
        model=scripted_model(turns),
        gateways=stub_gateway_factory(limits),
        spec=stub_spec(),
        limits=limits,
    )
    return await loop.run(case=CASE, strategy=StubStrategy(), model=STUB_MODEL, attempt=1)


async def test_one_fake_run_end_to_end() -> None:
    record = await run(STOCK, GOOD)
    assert record.outcome is RunOutcome.COMPLETED
    assert record.answer == Answered(value=12)
    assert len(record.usage) == 2
    (call,) = record.tool_calls
    assert call.result is not None
    assert '"count":2' in call.result.replace("\\", "").replace(" ", "")
    (event,) = record.gateway_events
    assert (event.path, event.query, event.status_code) == ("/api/stock/", "part=1&limit=10", 200)
    assert RunRecord.model_validate_json(record.model_dump_json()) == record


async def test_one_repair_then_failure() -> None:
    repaired = await run("twelve", GOOD)
    assert (repaired.outcome, repaired.format_repairs) == (RunOutcome.COMPLETED, 1)
    assert len(repaired.usage) == 2
    failed = await run("twelve")
    assert (failed.outcome, failed.format_repairs) == (RunOutcome.FORMAT_FAILURE, 1)
    assert failed.final_text == "twelve"


async def test_denied_request_is_a_tool_error_not_the_end() -> None:
    record = await run(ToolCallPart("api_get", {"path": "/api/user/me/"}), GOOD)
    assert record.outcome is RunOutcome.COMPLETED
    assert record.tool_calls[0].failed
    assert [e.outcome for e in record.gateway_events] == [GatewayOutcome.DENIED]


@pytest.mark.parametrize(
    "limit", [LimitName.MODEL_REQUESTS, LimitName.TOOL_CALLS, LimitName.TARGET_REQUESTS]
)
async def test_exhausted_limits_are_named(limit: LimitName) -> None:
    record = await run(STOCK, **{limit.value: 3})
    assert (record.outcome, record.exhausted_limit) == (RunOutcome.BUDGET_EXCEEDED, limit)
    assert len(record.gateway_events) == 3


async def test_timeout_is_a_budget_failure() -> None:
    record = await run(STOCK, run_seconds=0.000001)
    assert record.exhausted_limit is LimitName.RUN_SECONDS


async def test_long_responses_are_truncated_and_flagged() -> None:
    record = await run(STOCK, GOOD, response_chars=20)
    assert record.gateway_events[0].truncated
    assert "response_incomplete" in (record.tool_calls[0].result or "")
    assert '"truncated":true' in (record.tool_calls[0].result or "").replace(" ", "")
