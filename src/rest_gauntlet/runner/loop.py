"""The one run loop used for every strategy and model."""

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from opentelemetry import trace
from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.capabilities import Instrumentation
from pydantic_ai.exceptions import (
    AgentRunError,
    ModelAPIError,
    ModelAuthenticationError,
    ModelNotFoundError,
    ModelRequestRejectedError,
    OutputRetriesExceeded,
)
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    RetryPromptPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.instrumented import InstrumentationSettings
from pydantic_ai.usage import UsageLimits

from rest_gauntlet.contracts import (
    ApiGateway,
    BudgetExceeded,
    Case,
    FinalAnswer,
    FormatError,
    GatewayFactory,
    LimitName,
    Limits,
    ModelConfig,
    ReducedSpec,
    RunKey,
    RunOutcome,
    RunRecord,
    Strategy,
    StrategyBundle,
    StrategyContext,
    ToolCallRecord,
    parse_answer,
)

from .pace import TokenPacer
from .pricing import PriceTable
from .providers import ModelFactory
from .recorder import RecordedModel, RunRecorder, describe
from .spend import SpendCeilingReached, SpendLedger

# Starting a strategy, and closing it, are outside the run's own time limit.
SETUP_SECONDS = 60.0


@dataclass
class _Run:
    """What is known so far. Filled in as the run goes, so a failure loses nothing."""

    messages: list[ModelMessage] = field(default_factory=list)
    gateway: ApiGateway | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    timed_out: bool = False
    outcome: RunOutcome | None = None
    exhausted: LimitName | None = None
    error: str | None = None
    text: str | None = None
    answer: FinalAnswer | None = None
    repairs: int = 0

    def end(self, outcome: RunOutcome, error: str | None = None) -> None:
        self.outcome, self.error = outcome, error


class BenchmarkRunLoop:
    """Implements RunLoop. Pass `prices` and `ledger` together for any paid run."""

    def __init__(
        self,
        *,
        models: ModelFactory,
        gateways: GatewayFactory,
        spec: ReducedSpec,
        limits: Limits,
        prices: PriceTable | None = None,
        ledger: SpendLedger | None = None,
        tracer_provider: trace.TracerProvider | None = None,
        pacer: TokenPacer | None = None,
        spec_tokens: Mapping[str, int] | None = None,
    ) -> None:
        """`spec_tokens` is at least what the document counts as, by provider's model ID."""
        if (prices is None) != (ledger is None):
            raise ValueError("a spend ledger needs prices, and prices need a ledger")
        self._models = models
        self._gateways = gateways
        self._spec = spec
        self._limits = limits
        self._prices = prices
        self._ledger = ledger
        self._pacer = pacer
        self._spec_tokens = spec_tokens or {}
        # As it appears inside a JSON request body.
        self._spec_in_body = json.dumps(spec.compact_json, ensure_ascii=False)[1:-1].encode()
        self._tracer = trace.get_tracer("rest_gauntlet.runner", tracer_provider=tracer_provider)
        self._instrumentation = InstrumentationSettings(
            tracer_provider=tracer_provider,
            include_content=False,
            include_model_request_parameters=False,
        )

    def preflight(self, model: ModelConfig) -> None:
        """Raises if the model has bad settings, no key or no price. Sends nothing."""
        self._models.check(model)
        if self._prices:
            self._prices.find(model)

    async def run(
        self, *, case: Case, strategy: Strategy, model: ModelConfig, attempt: int
    ) -> RunRecord:
        key = RunKey(case_id=case.id, strategy=strategy.id, model=model.key, attempt=attempt)
        recorder = RunRecorder(
            run=uuid4().hex,
            model=model,
            limits=self._limits,
            ledger=self._ledger,
            pacer=self._pacer,
            counted=(self._spec_in_body, tokens)
            if (tokens := self._spec_tokens.get(model.model_id))
            else None,
        )
        run = _Run()
        with self._tracer.start_as_current_span(
            "gauntlet.run",
            attributes={
                "gauntlet.record_id": recorder.run,
                "gauntlet.case_id": key.case_id,
                "gauntlet.strategy": key.strategy,
                "gauntlet.model": key.model,
                "gauntlet.attempt": key.attempt,
            },
        ) as span:
            try:
                await self._attempt(run, recorder, key, case, strategy)
            except Exception as error:
                # After an ending is known, only clean-up can fail. That does not change it.
                if run.outcome is None:
                    _end_with_error(run, recorder, error)
            assert run.outcome is not None
            span.set_attribute("gauntlet.outcome", run.outcome)
        return RunRecord(
            record_id=recorder.run,
            key=key,
            started_at=run.started_at,
            finished_at=run.finished_at or datetime.now(UTC),
            outcome=run.outcome,
            exhausted_limit=run.exhausted,
            error=run.error,
            final_text=run.text,
            answer=run.answer,
            format_repairs=run.repairs,
            usage=tuple(recorder.usage),
            tool_calls=_tool_calls(recorder, run.messages),
            gateway_events=tuple(run.gateway.events) if run.gateway else (),
            paced_seconds=recorder.paced_seconds,
            limits_sha256=self._limits.digest(),
            spec_sha256=self._spec.sha256,
        )

    async def _attempt(
        self, run: _Run, recorder: RunRecorder, key: RunKey, case: Case, strategy: Strategy
    ) -> None:
        if self._prices:
            recorder.price = self._prices.find(recorder.model)
        now = asyncio.get_running_loop().time
        async with asyncio.timeout(SETUP_SECONDS) as clock, self._gateways(key) as gateway:
            run.gateway = gateway
            async with (
                self._models(recorder.model, recorder) as model,
                strategy.open(StrategyContext(gateway, self._spec)) as bundle,
            ):
                clock.reschedule(now() + self._limits.run_seconds)
                recorder.clock = clock
                run.started_at = datetime.now(UTC)
                try:
                    await self._ask(run, case, RecordedModel(model, recorder), bundle)
                except Exception as error:
                    # Settled here, because closing the strategy can raise an error of its own
                    # that replaces this one.
                    run.timed_out = clock.expired()
                    _end_with_error(run, recorder, error)
                    raise
                finally:
                    run.finished_at = datetime.now(UTC)
                    run.timed_out = clock.expired()
                    if not run.timed_out:
                        clock.reschedule(now() + SETUP_SECONDS)

    async def _ask(self, run: _Run, case: Case, model: Model, bundle: StrategyBundle) -> None:
        agent = Agent(
            model,
            output_type=str,
            instructions=bundle.instructions,
            toolsets=list(bundle.toolsets),
            # Bad tool calls are bounded by the tool-call limit. An empty reply must use the
            # run's own format repair, not a hidden one.
            retries={"tools": self._limits.tool_calls, "output": 0},
            capabilities=[Instrumentation(self._instrumentation)],
        )
        prompt = case.prompt()
        while True:
            history = list(run.messages)
            with capture_run_messages() as captured:
                try:
                    result = await agent.run(
                        prompt,
                        message_history=history,
                        usage_limits=UsageLimits(request_limit=None),
                    )
                    run.text = result.output
                except OutputRetriesExceeded:
                    run.text = ""
                finally:
                    run.messages = list(captured)
            try:
                run.answer = parse_answer(run.text, case.answer_format)
                return run.end(RunOutcome.COMPLETED)
            except FormatError as problem:
                if run.repairs >= self._limits.format_repairs:
                    return run.end(RunOutcome.FORMAT_FAILURE, str(problem))
                run.repairs += 1
                prompt = f"Your final answer was not valid. {problem}"


def _causes(error: BaseException) -> list[BaseException]:
    """The error and everything it wraps, since tool runners may group or chain."""
    found: list[BaseException] = []
    queue: list[BaseException | None] = [error]
    while queue:
        item = queue.pop(0)
        if item is None or item in found:
            continue
        found.append(item)
        if isinstance(item, BaseExceptionGroup):
            queue += item.exceptions
        queue.append(item.__cause__)
    return found


def _end_with_error(run: _Run, recorder: RunRecorder, error: Exception) -> None:
    causes = _causes(error)
    message = describe(error)
    if stop := next((e for e in causes if isinstance(e, SpendCeilingReached)), None):
        # Not the model's failure. The run needs a replacement once the ceiling is raised.
        return run.end(RunOutcome.INFRASTRUCTURE_ERROR, describe(stop))
    if budget := next((e for e in causes if isinstance(e, BudgetExceeded)), None):
        run.exhausted = budget.limit
        return run.end(RunOutcome.BUDGET_EXCEEDED, str(budget))
    if run.timed_out:
        run.exhausted = LimitName.RUN_SECONDS
        return run.end(RunOutcome.BUDGET_EXCEEDED, str(BudgetExceeded(LimitName.RUN_SECONDS)))
    return run.end(
        RunOutcome.MODEL_ERROR if _is_model_error(error) else RunOutcome.INFRASTRUCTURE_ERROR,
        message,
    )


def _is_model_error(error: Exception) -> bool:
    """Whether the model or its own request caused this, rather than an outage or our setup."""
    if isinstance(error, ModelAuthenticationError | ModelNotFoundError):
        return False
    if isinstance(error, ModelAPIError):
        return isinstance(error, ModelRequestRejectedError)
    return isinstance(error, AgentRunError)


def _tool_calls(recorder: RunRecorder, messages: list[ModelMessage]) -> tuple[ToolCallRecord, ...]:
    """Every call the model issued, with its result if it ran.

    Results are matched turn by turn, because some providers reuse call IDs between turns.
    """
    calls = recorder.tool_calls
    results: dict[int, tuple[str, bool]] = {}
    turn = range(0)
    for message in messages:
        if isinstance(message, ModelResponse):
            size = sum(isinstance(part, ToolCallPart) for part in message.parts)
            turn = range(turn.stop, turn.stop + size)
            continue
        for part in message.parts:
            if isinstance(part, ToolReturnPart):
                result = (part.model_response_str(), part.outcome != "success")
            elif isinstance(part, RetryPromptPart):
                result = (part.model_response(), True)
            else:
                continue
            for i in turn:
                if i not in results and calls[i].tool_call_id == part.tool_call_id:
                    results[i] = result
                    break
    records = []
    for i, call in enumerate(calls):
        text, failed = results.get(i, (None, False))
        records.append(
            ToolCallRecord(
                name=call.tool_name, arguments=call.args_as_json_str(), result=text, failed=failed
            )
        )
    return tuple(records)
