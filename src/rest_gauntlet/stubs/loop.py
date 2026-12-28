"""A minimal run loop that proves the contracts fit together. Phase 4 builds the real one.

It does not do provider retries or real usage mapping: token counts stay None.
"""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.exceptions import AgentRunError, UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models import Model
from pydantic_ai.usage import RunUsage, UsageLimits

from rest_gauntlet.contracts import (
    BudgetExceeded,
    Case,
    FinalAnswer,
    FormatError,
    GatewayEvent,
    GatewayFactory,
    LimitName,
    Limits,
    ModelConfig,
    ReducedSpec,
    RunKey,
    RunOutcome,
    RunRecord,
    Strategy,
    StrategyContext,
    ToolCallRecord,
    UsageRecord,
    parse_answer,
)


class StubRunLoop:
    def __init__(
        self, *, model: Model, gateways: GatewayFactory, spec: ReducedSpec, limits: Limits
    ) -> None:
        self._model = model
        self._gateways = gateways
        self._spec = spec
        self._limits = limits

    async def run(
        self, *, case: Case, strategy: Strategy, model: ModelConfig, attempt: int
    ) -> RunRecord:
        limits = self._limits
        key = RunKey(case_id=case.id, strategy=strategy.id, model=model.key, attempt=attempt)
        started = datetime.now(UTC)
        messages: list[ModelMessage] = []
        events: tuple[GatewayEvent, ...] = ()
        text: str | None = None
        answer: FinalAnswer | None = None
        exhausted: LimitName | None = None
        error: str | None = None
        repairs = 0
        usage = RunUsage()

        async with self._gateways(key) as gateway:
            try:
                async with (
                    asyncio.timeout(limits.run_seconds),
                    strategy.open(StrategyContext(gateway, self._spec)) as bundle,
                ):
                    agent = Agent(
                        self._model,
                        output_type=str,
                        instructions=bundle.instructions,
                        toolsets=list(bundle.toolsets),
                    )
                    prompt = case.prompt()
                    while True:
                        history = list(messages)
                        with capture_run_messages() as captured:
                            try:
                                result = await agent.run(
                                    prompt,
                                    message_history=history,
                                    usage=usage,
                                    usage_limits=UsageLimits(
                                        request_limit=limits.model_requests,
                                        tool_calls_limit=limits.tool_calls,
                                    ),
                                )
                            finally:
                                messages = list(captured)
                        text = result.output
                        try:
                            answer = parse_answer(text, case.answer_format)
                            outcome = RunOutcome.COMPLETED
                            break
                        except FormatError as problem:
                            error = str(problem)
                            if repairs >= limits.format_repairs:
                                outcome = RunOutcome.FORMAT_FAILURE
                                break
                            repairs += 1
                            prompt = f"Your final answer was not valid. {problem}"
            except BudgetExceeded as problem:
                outcome, exhausted, error = (
                    RunOutcome.BUDGET_EXCEEDED,
                    problem.limit,
                    str(problem),
                )
            except UsageLimitExceeded as problem:
                exhausted = (
                    LimitName.MODEL_REQUESTS
                    if usage.requests >= limits.model_requests
                    else LimitName.TOOL_CALLS
                )
                outcome, error = RunOutcome.BUDGET_EXCEEDED, str(problem)
            except TimeoutError:
                outcome, exhausted = RunOutcome.BUDGET_EXCEEDED, LimitName.RUN_SECONDS
            except AgentRunError as problem:
                outcome, error = RunOutcome.MODEL_ERROR, str(problem)
            events = tuple(gateway.events)

        return RunRecord(
            record_id=uuid4().hex,
            key=key,
            started_at=started,
            finished_at=datetime.now(UTC),
            outcome=outcome,
            exhausted_limit=exhausted,
            error=None if outcome is RunOutcome.COMPLETED else error,
            final_text=text,
            answer=answer,
            format_repairs=repairs,
            usage=_usage(messages, model),
            tool_calls=_tool_calls(messages),
            gateway_events=events,
            limits_sha256=limits.digest(),
            spec_sha256=self._spec.sha256,
        )


def _usage(messages: list[ModelMessage], model: ModelConfig) -> tuple[UsageRecord, ...]:
    return tuple(
        UsageRecord(
            route=model.route,
            model_id=model.model_id,
            started_at=m.timestamp,
            finished_at=m.timestamp,
        )
        for m in messages
        if isinstance(m, ModelResponse)
    )


def _tool_calls(messages: list[ModelMessage]) -> tuple[ToolCallRecord, ...]:
    parts = [part for m in messages for part in m.parts]
    results = {p.tool_call_id: p for p in parts if isinstance(p, ToolReturnPart)}
    calls = []
    for part in parts:
        if isinstance(part, ToolCallPart):
            result = results.get(part.tool_call_id)
            calls.append(
                ToolCallRecord(
                    name=part.tool_name,
                    arguments=part.args_as_json_str(),
                    result=result.model_response_str() if result else None,
                    failed=result is not None and result.outcome != "success",
                )
            )
    return tuple(calls)
