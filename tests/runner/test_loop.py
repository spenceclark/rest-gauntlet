import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from anyio import BrokenResourceError
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import FunctionToolset
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from rest_gauntlet.contracts import (
    Answered,
    BudgetExceeded,
    LimitName,
    RunLoop,
    RunOutcome,
    StrategyBundle,
    StrategyContext,
    StrategyId,
)
from rest_gauntlet.runner import BenchmarkRunLoop
from rest_gauntlet.runner import loop as loop_module
from rest_gauntlet.stubs import STUB_MODEL, StubStrategy, stub_gateway_factory, stub_spec

from .helpers import CASE, GOOD, LIMITS, STOCK, FixedModel, run_scripted, scripted


class ToolStrategy:
    """One tool that does whatever the test passes in."""

    id = StrategyId.A

    def __init__(
        self,
        action: Any = None,
        open_seconds: float = 0,
        close_error: Exception | None = None,
    ) -> None:
        self._action = action
        self._open_seconds = open_seconds
        self._close_error = close_error

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        await asyncio.sleep(self._open_seconds)
        toolset: FunctionToolset[None] = FunctionToolset()

        @toolset.tool_plain
        async def act() -> str:
            return str(await self._action())

        try:
            yield StrategyBundle(instructions="Use act.", toolsets=(toolset,))
        finally:
            if self._close_error:
                # Replaces the run's own error, as a broken MCP connection does when it closes.
                raise self._close_error from None


ACT = ToolCallPart("act", {})


async def test_a_run_end_to_end() -> None:
    record = await run_scripted(STOCK, GOOD)
    assert record.outcome is RunOutcome.COMPLETED
    assert record.answer == Answered(value=12)
    assert record.final_text == GOOD
    assert len(record.usage) == 2
    assert record.usage[0].output_tokens is None
    (call,) = record.tool_calls
    assert not call.failed
    assert '"count":2' in (call.result or "").replace("\\", "").replace(" ", "")
    assert len(record.gateway_events) == 1


@pytest.mark.parametrize("bad", ["twelve", "", "   "])
async def test_one_format_repair_even_for_an_empty_reply(bad: str) -> None:
    repaired = await run_scripted(bad, GOOD)
    assert (repaired.outcome, repaired.format_repairs) == (RunOutcome.COMPLETED, 1)
    assert len(repaired.usage) == 2
    failed = await run_scripted(bad)
    assert (failed.outcome, failed.format_repairs) == (RunOutcome.FORMAT_FAILURE, 1)
    assert len(failed.usage) == 2


async def test_the_repair_message_has_only_the_validation_error() -> None:
    prompts: list[str] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        parts = [part for message in messages for part in message.parts]
        prompts[:] = [str(p.content) for p in parts if isinstance(p, UserPromptPart)]
        return ModelResponse(parts=[TextPart(GOOD if len(prompts) > 1 else '{"status": "x"}')])

    loop = BenchmarkRunLoop(
        models=FixedModel(FunctionModel(reply)),
        gateways=stub_gateway_factory(LIMITS),
        spec=stub_spec(),
        limits=LIMITS,
    )
    await loop.run(case=CASE, strategy=StubStrategy(), model=STUB_MODEL, attempt=1)
    assert prompts == [
        CASE.prompt(),
        "Your final answer was not valid. status or reason is missing, unknown or has extra keys",
    ]


@pytest.mark.parametrize(
    "limit", [LimitName.MODEL_REQUESTS, LimitName.TOOL_CALLS, LimitName.TARGET_REQUESTS]
)
async def test_limits_allow_exactly_their_value(limit: LimitName) -> None:
    changes: dict[str, Any] = {limit.value: 3}
    record = await run_scripted(STOCK, **changes)
    assert (record.outcome, record.exhausted_limit) == (RunOutcome.BUDGET_EXCEEDED, limit)
    assert len(record.gateway_events) == 3
    # Two tool calls and an answer use three requests.
    record = await run_scripted(STOCK, STOCK, GOOD, model_requests=3, tool_calls=2)
    assert record.outcome is RunOutcome.COMPLETED


async def test_failed_and_unknown_tool_calls_use_the_limit() -> None:
    denied = ToolCallPart("api_get", {"path": "/api/user/me/"})
    invalid = ToolCallPart("api_get", {"wrong": 1})
    unknown = ToolCallPart("no_such_tool", {})
    for call in (denied, invalid, unknown):
        record = await run_scripted(call, tool_calls=4)
        assert record.exhausted_limit is LimitName.TOOL_CALLS
        assert [c.failed for c in record.tool_calls] == [True] * 4 + [False]
        assert record.tool_calls[-1].result is None


async def test_a_batch_over_the_limit_runs_none_of_its_calls() -> None:
    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart("api_get", STOCK.args) for _ in range(3)])

    limits = LIMITS.model_copy(update={"tool_calls": 5})
    loop = BenchmarkRunLoop(
        models=FixedModel(FunctionModel(reply)),
        gateways=stub_gateway_factory(limits),
        spec=stub_spec(),
        limits=limits,
    )
    record = await loop.run(case=CASE, strategy=StubStrategy(), model=STUB_MODEL, attempt=1)
    assert record.exhausted_limit is LimitName.TOOL_CALLS
    assert (len(record.tool_calls), len(record.gateway_events)) == (6, 3)


async def test_budget_errors_are_found_inside_groups_and_causes() -> None:
    async def grouped() -> None:
        raise ExceptionGroup("tasks", [BudgetExceeded(LimitName.TARGET_SECONDS)])

    async def chained() -> None:
        raise RuntimeError("wrapped") from BudgetExceeded(LimitName.TARGET_SECONDS)

    for action in (grouped, chained):
        record = await run_scripted(ACT, strategy=ToolStrategy(action))
        assert record.exhausted_limit is LimitName.TARGET_SECONDS


async def test_the_time_limit_ends_a_slow_tool() -> None:
    record = await run_scripted(
        ACT, strategy=ToolStrategy(lambda: asyncio.sleep(30)), run_seconds=0.3
    )
    assert record.exhausted_limit is LimitName.RUN_SECONDS
    assert [c.name for c in record.tool_calls] == ["act"]


@pytest.mark.parametrize(
    ("error", "outcome", "limit"),
    [
        (BudgetExceeded(LimitName.TARGET_REQUESTS), RunOutcome.BUDGET_EXCEEDED, "target_requests"),
        (None, RunOutcome.BUDGET_EXCEEDED, "run_seconds"),
        (UnexpectedModelBehavior("bad"), RunOutcome.MODEL_ERROR, None),
        (ConnectionResetError("lost"), RunOutcome.INFRASTRUCTURE_ERROR, None),
    ],
)
async def test_an_error_while_closing_does_not_hide_how_the_run_ended(
    error: Exception | None, outcome: RunOutcome, limit: str | None
) -> None:
    async def act() -> None:
        if error is None:
            await asyncio.sleep(30)
        else:
            raise error

    strategy = ToolStrategy(act, close_error=BrokenResourceError())
    changes = {"run_seconds": 0.3} if error is None else {}
    record = await run_scripted(ACT, GOOD, strategy=strategy, **changes)
    assert (record.outcome, record.exhausted_limit) == (outcome, limit)
    assert "BrokenResourceError" not in (record.error or "")


async def test_an_error_while_closing_does_not_undo_an_answer() -> None:
    record = await run_scripted(GOOD, strategy=ToolStrategy(close_error=BrokenResourceError()))
    assert (record.outcome, record.error) == (RunOutcome.COMPLETED, None)


async def test_strategy_setup_is_outside_the_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    record = await run_scripted(GOOD, strategy=ToolStrategy(open_seconds=0.8), run_seconds=0.5)
    assert record.outcome is RunOutcome.COMPLETED
    assert (record.finished_at - record.started_at).total_seconds() < 0.5

    monkeypatch.setattr(loop_module, "SETUP_SECONDS", 0.1)
    record = await run_scripted(GOOD, strategy=ToolStrategy(open_seconds=30))
    assert record.outcome is RunOutcome.INFRASTRUCTURE_ERROR


async def test_a_harness_bug_still_gives_a_record() -> None:
    async def broken() -> None:
        raise KeyError("oops")

    record = await run_scripted(ACT, strategy=ToolStrategy(broken))
    assert record.outcome is RunOutcome.INFRASTRUCTURE_ERROR
    assert "KeyError" in (record.error or "")


async def test_a_timeout_error_from_a_tool_is_not_the_time_limit() -> None:
    async def broken() -> None:
        raise TimeoutError

    record = await run_scripted(ACT, strategy=ToolStrategy(broken))
    assert (record.outcome, record.exhausted_limit) == (RunOutcome.INFRASTRUCTURE_ERROR, None)


async def test_spans_cover_the_run_turns_and_tools_without_content() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    loop: RunLoop = BenchmarkRunLoop(
        models=scripted([STOCK, GOOD]),
        gateways=stub_gateway_factory(LIMITS),
        spec=stub_spec(),
        limits=LIMITS,
        tracer_provider=provider,
    )
    await loop.run(case=CASE, strategy=StubStrategy(), model=STUB_MODEL, attempt=1)
    spans = exporter.get_finished_spans()
    names = [span.name for span in spans]
    assert names.count("gauntlet.run") == 1
    assert len([n for n in names if n.startswith("chat ")]) == 2
    assert len([n for n in names if n.startswith("execute_tool ")]) == 1
    assert len({span.context.trace_id for span in spans if span.context}) == 1
    assert CASE.question not in str([dict(span.attributes or {}) for span in spans])
