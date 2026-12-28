"""Made-up runs with known results. No real case, model price or answer is used."""

import random
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from rest_gauntlet.analysis.data import ModelTable, Study, build_study
from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    CaseKey,
    Category,
    ClarificationReason,
    Family,
    FinalAnswer,
    GatewayEvent,
    GatewayOutcome,
    LimitName,
    Limits,
    ModelConfig,
    NeedsClarification,
    ReferenceRequest,
    Route,
    RunKey,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Split,
    StrategyId,
    ToolCallRecord,
    UsageRecord,
)
from rest_gauntlet.evaluation.regrade import regrade
from rest_gauntlet.runner import Manifest, Price, PriceTable
from rest_gauntlet.runner.pricing import Rates

START = datetime(2026, 1, 1, tzinfo=UTC)
LIMITS = Limits.load(Path(__file__).parents[2] / "config/limits.toml")
RIGHT = Answered(value=1)
WRONG = Answered(value=2)
ABSTAIN = NeedsClarification(reason=ClarificationReason.AMBIGUOUS_IDENTIFIER)
OTHER_REASON = NeedsClarification(reason=ClarificationReason.AMBIGUOUS_TERM)

DIRECT = ModelConfig(
    key="direct", family=Family.CLAUDE, route=Route.ANTHROPIC, model_id="test-direct"
)
ROUTED = ModelConfig(
    key="routed",
    family=Family.QWEN,
    route=Route.OPENROUTER,
    model_id="test/routed",
    upstream="alibaba",
)
MODELS = ModelTable(model=(DIRECT, ROUTED))
# One dollar, a tenth and ten dollars per million tokens, so costs can be checked by eye.
PRICES = PriceTable(
    price=tuple(
        Price(
            route=model.route,
            model_id=model.model_id,
            upstream=model.upstream,
            source="made up",
            checked=date(2026, 1, 1),
            rates=Rates(input=Decimal(1), cache_read=Decimal("0.1"), output=Decimal(10)),
        )
        for model in MODELS.model
    )
)


def case(case_id: str, category: Category = Category.LOOKUP) -> Case:
    return Case(
        id=case_id,
        split=Split.DEV,
        category=category,
        template_id=case_id,
        question="Made up?",
        answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
    )


def key_for(item: Case) -> CaseKey:
    if item.category is Category.UNANSWERABLE:
        return CaseKey(case_id=item.id, expected=ABSTAIN)
    return CaseKey(
        case_id=item.id,
        expected=RIGHT,
        sql="select 1",
        reference_requests=(ReferenceRequest(path="/api/part/"),),
    )


def usage(**fields: Any) -> UsageRecord:
    """1,000 regular input, 10,000 cached and 100 output tokens: $0.003, or $0.012 uncached."""
    known = {
        "route": "anthropic",
        "model_id": "test-direct-2026-01-01",
        "request_id": "req",
        "started_at": START,
        "finished_at": START,
        "uncached_input_tokens": 1000,
        "cache_read_tokens": 10_000,
        "output_tokens": 100,
        "native": {"input_tokens": 1000},
    }
    return UsageRecord.model_validate(known | fields)


def failed_usage(error: str) -> UsageRecord:
    return UsageRecord(
        route="anthropic", model_id="test-direct", started_at=START, finished_at=START, error=error
    )


def event(outcome: GatewayOutcome = GatewayOutcome.RESPONSE, **fields: Any) -> GatewayEvent:
    known = {"method": "GET", "path": "/api/part/", "query": "", "seconds": 0.5}
    return GatewayEvent.model_validate(known | {"outcome": outcome, "started_at": START} | fields)


def record(
    case_id: str,
    result: FinalAnswer | RunOutcome | LimitName = RIGHT,
    *,
    strategy: StrategyId = StrategyId.A,
    model: str = "direct",
    attempt: int = 1,
    seconds: float = 10,
    usages: Sequence[UsageRecord] | None = None,
    events: Sequence[GatewayEvent] = (),
    tools: int = 0,
    name: str = "",
    replaces: str | None = None,
) -> RunRecord:
    """`result` is an answer, a failed outcome, or the limit that ended the run."""
    outcome, answer, limit = RunOutcome.COMPLETED, None, None
    if isinstance(result, LimitName):
        outcome, limit = RunOutcome.BUDGET_EXCEEDED, result
    elif isinstance(result, RunOutcome):
        outcome = result
    else:
        answer = result
    key = RunKey(case_id=case_id, strategy=strategy, model=model, attempt=attempt)
    return RunRecord(
        record_id=name or str(key),
        key=key,
        started_at=START,
        finished_at=START + timedelta(seconds=seconds),
        outcome=outcome,
        exhausted_limit=limit,
        answer=answer,
        usage=tuple((usage(),) if usages is None else usages),
        tool_calls=(ToolCallRecord(name="api_get", arguments="{}"),) * tools,
        gateway_events=tuple(events),
        limits_sha256=LIMITS.digest(),
        spec_sha256="spec",
        replaces=replaces,
    )


def study(
    cases: Sequence[Case],
    records: Sequence[RunRecord],
    *,
    unrecorded: Iterable[RunKey] = (),
    journal: Mapping[str, Decimal] | None = None,
) -> Study:
    """Graded by the real grader. The schedule is every record's key, plus `unrecorded`."""
    schedule = tuple(dict.fromkeys([*(r.key for r in records), *unrecorded]))
    return build_study(
        manifests=[Manifest(seed=1, inputs={}, schedule=schedule)],
        records=records,
        grades=regrade(cases, [key_for(item) for item in cases], records),
        cases=cases,
        models=MODELS,
        prices=PRICES,
        journal=journal,
    )


def random_records(
    rng: random.Random,
    cases: Sequence[Case],
    chances: Mapping[StrategyId, Mapping[str, float]],
    *,
    models: Sequence[str] = ("direct",),
    attempts: int = 3,
) -> list[RunRecord]:
    """Each attempt passes with its strategy's chance for that question."""
    return [
        record(
            item.id,
            _answer(item, rng.random() < chances[strategy][item.id]),
            strategy=strategy,
            model=model,
            attempt=attempt,
            seconds=rng.uniform(5, 100),
            tools=rng.randint(1, 10),
            events=[event(body_bytes=rng.randint(100, 50_000))] * rng.randint(1, 8),
        )
        for attempt in range(1, attempts + 1)
        for item in cases
        for model in models
        for strategy in chances
    ]


def _answer(item: Case, right: bool) -> FinalAnswer:
    if item.category is Category.UNANSWERABLE:
        return ABSTAIN if right else WRONG
    return RIGHT if right else WRONG
