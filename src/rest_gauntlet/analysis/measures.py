"""Everything counted for one model and strategy, and the paired comparisons between them."""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import combinations, pairwise
from math import ceil
from statistics import median

from rest_gauntlet.contracts import (
    Category,
    GatewayEvent,
    GatewayOutcome,
    LimitName,
    RunKey,
    RunRecord,
    StrategyId,
    UsageRecord,
)
from rest_gauntlet.evaluation.grading import Verdict
from rest_gauntlet.runner import Price, estimated_cost, uncached_equivalent

from .bootstrap import Interval, paired_interval
from .data import Run, Study

TOKEN_FIELDS = (
    "uncached_input_tokens",
    "cache_read_tokens",
    "cache_write_5m_tokens",
    "cache_write_30m_tokens",
    "cache_write_1h_tokens",
    "output_tokens",
    "reasoning_tokens",
)
_REJECTED = re.compile(r"HTTP [45]\d\d: ")
_PROVIDER_ERROR = re.compile(r"HTTP \d{3}: ")


@dataclass(frozen=True)
class Total[T: (int, Decimal)]:
    """A sum over the requests where the value is known, and how many of them that is."""

    known: T
    requests: int
    of: int

    @property
    def complete(self) -> bool:
        return self.requests == self.of


@dataclass(frozen=True)
class Spread:
    median: float
    p95: float


@dataclass(frozen=True)
class QuestionScore:
    case_id: str
    passes: int
    scored: int
    scheduled: int


@dataclass(frozen=True)
class Load:
    """What one run used, in the units of config/limits.toml."""

    run_seconds: float
    model_requests: int
    tool_calls: int
    target_requests: int
    target_seconds: float
    payload_bytes: int

    @classmethod
    def of(cls, record: RunRecord) -> Load:
        sent = sent_requests(record)
        return cls(
            run_seconds=run_seconds(record),
            model_requests=len(record.usage),
            tool_calls=len(record.tool_calls),
            target_requests=len(sent),
            target_seconds=sum(event.seconds for event in sent),
            payload_bytes=sum(event.body_bytes or 0 for event in sent),
        )


@dataclass(frozen=True)
class Cell:
    """One model and strategy. Scores and load use scored runs. Tokens and cost use every run."""

    model: str
    strategy: StrategyId
    scheduled: int
    missing: int
    replaced: int
    verdicts: Counter[Verdict]
    answerable: int
    unanswerable: int
    questions: tuple[QuestionScore, ...]
    by_category: dict[Category, tuple[int, int]]
    loads: tuple[Load, ...]
    passed_loads: tuple[Load, ...]
    limit_hits: Counter[LimitName]
    denied: int
    unanswered: int
    """Requests sent to InvenTree that got no response: timed out, lost or cancelled."""
    truncated: int
    provider_retries: int
    """Requests sent again after an error the provider returned, such as a 429 or 5xx."""
    transport_retries: int
    """Requests sent again after a lost connection."""
    provider_wait_seconds: float
    """Waiting before those provider retries. Not part of any run's time."""
    tokens: dict[str, Total[int]]
    provider_cost: Total[Decimal]
    estimated_cost: Total[Decimal]
    uncached_equivalent: Total[Decimal]
    spend: Total[Decimal]
    outage_spend: Total[Decimal]
    """The part of `spend` that went on outages, replaced or not."""

    @property
    def outages(self) -> int:
        """Attempts whose latest record is still an outage."""
        return self.verdicts[Verdict.INFRASTRUCTURE_ERROR]

    @property
    def scored(self) -> int:
        return self.answerable + self.unanswerable

    @property
    def passes(self) -> int:
        return self.verdicts[Verdict.CORRECT_ANSWER] + self.verdicts[Verdict.CORRECT_ABSTENTION]

    @property
    def incorrect_assertions(self) -> int:
        return self.verdicts[Verdict.WRONG_ANSWER] + self.verdicts[Verdict.UNSUPPORTED_ANSWER]

    @property
    def cost_per_correct(self) -> Decimal | None:
        """All spend over passes. Undefined without a pass, and a minimum if spend is."""
        return self.spend.known / self.passes if self.passes else None

    @property
    def consistency(self) -> Counter[str]:
        """Questions by whether their repeats agree. Those with an unscored attempt are apart."""
        counts: Counter[str] = Counter()
        for q in self.questions:
            if q.scored < q.scheduled:
                counts["incomplete"] += 1
            elif q.passes == q.scored:
                counts["all"] += 1
            else:
                counts["some" if q.passes else "none"] += 1
        return counts


@dataclass(frozen=True)
class Comparison:
    """`second` minus `first`, over questions with a scored attempt in both."""

    model: str
    first: StrategyId
    second: StrategyId
    answerable_only: bool
    questions: int
    dropped: int
    better: int
    worse: int
    interval: Interval | None


def spread(values: Iterable[float]) -> Spread | None:
    """p95 is the nearest rank: the smallest value that at least 95% of runs do not exceed."""
    ordered = sorted(values)
    if not ordered:
        return None
    return Spread(median(ordered), ordered[ceil(len(ordered) * 95 / 100) - 1])


def build_cells(study: Study) -> list[Cell]:
    """In model, then strategy, order. Pairs that were never scheduled have no cell."""
    scheduled: dict[tuple[str, StrategyId], list[RunKey]] = defaultdict(list)
    runs: dict[tuple[str, StrategyId], list[Run]] = defaultdict(list)
    for key in study.schedule:
        scheduled[key.model, key.strategy].append(key)
    for run in study.runs:
        runs[run.record.key.model, run.record.key.strategy].append(run)
    return [
        _cell(study, model, strategy, scheduled[model, strategy], runs[model, strategy])
        for model in study.model_keys
        for strategy in study.strategies
        if (model, strategy) in scheduled
    ]


def _cell(
    study: Study, model: str, strategy: StrategyId, keys: Sequence[RunKey], runs: Sequence[Run]
) -> Cell:
    current = [run for run in runs if run.current]
    scored = [run for run in current if run.scored]
    per_question: dict[str, list[Run]] = defaultdict(list)
    for run in scored:
        per_question[run.record.key.case_id].append(run)
    unanswerable = sum(_category(study, r) is Category.UNANSWERABLE for r in scored)
    requests = [usage for run in runs for usage in run.record.usage]
    retried = [error for run in runs for error in retried_errors(run.record)]
    provider_retries = sum(bool(_PROVIDER_ERROR.match(error)) for error in retried)
    price = study.prices[model]
    return Cell(
        model=model,
        strategy=strategy,
        scheduled=len(keys),
        missing=len(keys) - len(current),
        replaced=len(runs) - len(current),
        verdicts=Counter(run.grade.verdict for run in current),
        answerable=len(scored) - unanswerable,
        unanswerable=unanswerable,
        questions=tuple(
            QuestionScore(
                case_id=case_id,
                passes=sum(run.grade.passed for run in per_question[case_id]),
                scored=len(per_question[case_id]),
                scheduled=count,
            )
            for case_id, count in sorted(Counter(key.case_id for key in keys).items())
        ),
        by_category={
            category: (sum(run.grade.passed for run in group), len(group))
            for category in Category
            if (group := [run for run in scored if _category(study, run) is category])
        },
        loads=tuple(Load.of(run.record) for run in scored),
        passed_loads=tuple(Load.of(run.record) for run in scored if run.grade.passed),
        limit_hits=Counter(r.record.exhausted_limit for r in scored if r.record.exhausted_limit),
        denied=sum(
            event.outcome is GatewayOutcome.DENIED
            for run in scored
            for event in run.record.gateway_events
        ),
        unanswered=sum(
            event.outcome is not GatewayOutcome.RESPONSE
            for run in scored
            for event in sent_requests(run.record)
        ),
        truncated=sum(event.truncated for run in scored for event in run.record.gateway_events),
        provider_retries=provider_retries,
        transport_retries=len(retried) - provider_retries,
        provider_wait_seconds=sum(provider_wait_seconds(run.record) for run in runs),
        tokens={
            name: _total([getattr(usage, name) for usage in requests if not rejected(usage)], 0)
            for name in TOKEN_FIELDS
        },
        provider_cost=total_cost(requests, price, provider_cost),
        estimated_cost=total_cost(requests, price, estimated_cost),
        uncached_equivalent=total_cost(requests, price, uncached_equivalent),
        spend=total_cost(requests, price, spend),
        outage_spend=total_cost(
            [
                usage
                for run in runs
                if run.grade.verdict is Verdict.INFRASTRUCTURE_ERROR
                for usage in run.record.usage
            ],
            price,
            spend,
        ),
    )


def _category(study: Study, run: Run) -> Category:
    return study.cases[run.record.key.case_id].category


def sent_requests(record: RunRecord) -> list[GatewayEvent]:
    return [e for e in record.gateway_events if e.outcome is not GatewayOutcome.DENIED]


def retried_errors(record: RunRecord) -> list[str]:
    """Any other failure ends the run, so a failed request with another after it was retried."""
    return [usage.error for usage in record.usage[:-1] if usage.error]


def provider_wait_seconds(record: RunRecord) -> float:
    """Time between a provider's error and the retry, which the run's clock leaves out."""
    return sum(
        (after.started_at - failed.finished_at).total_seconds()
        for failed, after in pairwise(record.usage)
        if failed.error and _PROVIDER_ERROR.match(failed.error)
    )


def run_seconds(record: RunRecord) -> float:
    """Start to final answer, without waiting for a provider's error or token limit."""
    elapsed = (record.finished_at - record.started_at).total_seconds()
    return elapsed - provider_wait_seconds(record) - record.paced_seconds


def rejected(usage: UsageRecord) -> bool:
    """The provider refused the request with a 4xx or 5xx and reported no usage.

    The spend ledger charges these nothing, so they are left out of token and cost coverage.
    """
    return bool(usage.error and _REJECTED.match(usage.error)) and not usage.native


def provider_cost(usage: UsageRecord, price: Price) -> Decimal | None:
    if usage.provider_cost is not None and usage.provider_cost_currency != price.currency:
        raise ValueError(f"cannot add {usage.provider_cost_currency} to {price.currency}")
    return usage.provider_cost


def spend(usage: UsageRecord, price: Price) -> Decimal | None:
    """The provider's own figure where there is one, otherwise the estimate."""
    if usage.provider_cost is None:
        return estimated_cost(usage, price)
    return provider_cost(usage, price)


def total_cost(
    requests: Iterable[UsageRecord],
    price: Price,
    cost: Callable[[UsageRecord, Price], Decimal | None],
) -> Total[Decimal]:
    return _total([cost(usage, price) for usage in requests if not rejected(usage)], Decimal(0))


def _total[T: (int, Decimal)](values: Sequence[T | None], zero: T) -> Total[T]:
    known = [value for value in values if value is not None]
    return Total(sum(known, zero), len(known), len(values))


def compare(study: Study, cells: Sequence[Cell]) -> list[Comparison]:
    """Every pair of strategies within each model, over all questions and answerable ones."""
    found = []
    for model in study.model_keys:
        rows = [cell for cell in cells if cell.model == model]
        for first, second in combinations(rows, 2):
            for answerable_only in (False, True):
                found.append(_compare(study, first, second, answerable_only))
    return found


def _compare(study: Study, first: Cell, second: Cell, answerable_only: bool) -> Comparison:
    def rates(cell: Cell) -> dict[str, Fraction | None]:
        return {
            q.case_id: Fraction(q.passes, q.scored) if q.scored else None
            for q in cell.questions
            if not answerable_only or study.cases[q.case_id].category is not Category.UNANSWERABLE
        }

    before, after = rates(first), rates(second)
    case_ids = before.keys() | after.keys()
    differences = [
        new - old
        for case_id in case_ids
        if (old := before.get(case_id)) is not None and (new := after.get(case_id)) is not None
    ]
    return Comparison(
        model=first.model,
        first=first.strategy,
        second=second.strategy,
        answerable_only=answerable_only,
        questions=len(differences),
        dropped=len(case_ids) - len(differences),
        better=sum(d > 0 for d in differences),
        worse=sum(d < 0 for d in differences),
        interval=paired_interval(differences),
    )
