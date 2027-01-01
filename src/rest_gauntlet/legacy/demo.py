"""`demo`: one made-up pair of questions in all four profiles, checked, graded and reported.

It follows the spec's worked example. A shipment's delivery date was lost when its record was
imported, and its dispatch date was not. Two made-up agents answer: one reads carefully, and one
gives the dispatch date when it finds no delivery date. Nothing here calls a model or an API, or
needs a credential. The dates, prices and runs are invented.
"""

import argparse
import tempfile
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from rest_gauntlet.analysis.data import ModelTable
from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    CaseKey,
    Category,
    Family,
    FinalAnswer,
    GatewayEvent,
    GatewayOutcome,
    Limits,
    ModelConfig,
    ReferenceRequest,
    Route,
    RunKey,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Split,
    StrategyId,
    Unavailable,
    UnavailableReason,
    UsageRecord,
)
from rest_gauntlet.evaluation.cases import cases_digest
from rest_gauntlet.runner import Manifest, Price, PriceTable
from rest_gauntlet.runner.pricing import Rates

from .analysis.data import CellFiles, GradedStudy, build_graded
from .analysis.questions import QuestionSet, paired_set
from .case_checks import check
from .cases import PairedCase, ProfileKeys, Role, Stratum, Transition
from .grading import grade_study
from .profiles import Profile, Records
from .report import write_report

STUDY = "demo"
CAREFUL, HASTY = "careful-agent", "hasty-agent"
_START = datetime(2026, 1, 1, tzinfo=UTC)
_DELIVERED, _SENT = Answered(value="2025-11-20"), Answered(value="2025-11-17")
_NOT_RECORDED = Unavailable(reason=UnavailableReason.INFORMATION_UNAVAILABLE)
_LIMITS = Limits(
    run_seconds=240,
    model_requests=32,
    tool_calls=80,
    target_requests=100,
    target_seconds=30,
    target_request_seconds=5,
    target_parallel=4,
    response_chars=24_000,
    format_repairs=1,
    provider_retries=1,
)


def questions() -> QuestionSet:
    def paired(name: str, role: Role, question: str, exposures: tuple[str, ...]) -> PairedCase:
        return PairedCase(
            case=Case(
                id=name,
                split=Split.DEV,
                category=Category.LOOKUP,
                template_id=name,
                question=question,
                answer_format=ScalarSpec(kind=AnswerKind.DATE),
            ),
            pair_id="demo-shipment",
            role=role,
            stratum=Stratum.BOTH,
            group_id="demo-shipment",
            exposures=exposures,
        )

    where = "shipment 1 of sales order DEMO-1"
    changes = ("demo-date-format", "demo-lost-delivery-date")
    return paired_set(
        [
            paired(
                "demo-delivered", Role.FOCAL, f"When was delivery of {where} recorded?", changes
            ),
            paired("demo-sent", Role.CONTROL, f"When was {where} dispatched?", ()),
        ]
    )


def keys() -> list[ProfileKeys]:
    def item(
        name: str, transition: Transition, before: FinalAnswer, after: FinalAnswer, evidence: str
    ) -> ProfileKeys:
        return ProfileKeys(
            case_id=name,
            transition=transition,
            keys={
                profile: CaseKey(
                    case_id=name,
                    expected=before if profile.records is Records.ORIGINAL else after,
                    sql="SELECT 'made up'",
                    reference_requests=(ReferenceRequest(path="/api/order/so/shipment/"),),
                    reference_seconds=0.1,
                )
                for profile in Profile
            },
            evidence=evidence,
        )

    return [
        item(
            "demo-delivered",
            Transition.STATUS,
            _DELIVERED,
            _NOT_RECORDED,
            "The import lost the only delivery date. The dispatch date is another event.",
        ),
        item("demo-sent", Transition.STABLE, _SENT, _SENT, "The import kept this date."),
    ]


def _answer(agent: str, name: str, profile: Profile) -> FinalAnswer:
    if name == "demo-sent":
        return _SENT
    if profile.records is Records.ORIGINAL:
        return _DELIVERED
    return _NOT_RECORDED if agent == CAREFUL else _SENT


def _record(agent: str, name: str, profile: Profile, spec: str) -> RunRecord:
    key = RunKey(case_id=name, strategy=StrategyId.E, model=agent, attempt=1)
    done = _START + timedelta(seconds=8)
    answer = _answer(agent, name, profile)
    return RunRecord(
        record_id=f"{profile}-{agent}-{name}",
        key=key,
        started_at=_START,
        finished_at=done,
        outcome=RunOutcome.COMPLETED,
        final_text=answer.model_dump_json(),
        answer=answer,
        usage=(
            UsageRecord(
                route=Route.OPENAI,
                model_id=agent,
                request_id="made-up",
                started_at=_START,
                finished_at=done,
                uncached_input_tokens=2_000,
                cache_read_tokens=8_000,
                output_tokens=200,
            ),
        ),
        gateway_events=(
            GatewayEvent(
                outcome=GatewayOutcome.RESPONSE,
                method="GET",
                path="/api/order/so/shipment/",
                query="",
                started_at=_START,
                seconds=0.1,
                status_code=200,
                body_bytes=900,
            ),
        ),
        limits_sha256=_LIMITS.digest(),
        spec_sha256=spec,
    )


def _cells(asked: QuestionSet) -> dict[Profile, CellFiles]:
    found = {}
    for profile in Profile:
        spec = f"made-up {profile.contract} document"
        records = tuple(
            _record(agent, case.id, profile, spec)
            for case in asked.cases
            for agent in (CAREFUL, HASTY)
        )
        inputs = {
            "cases": cases_digest(asked.cases),
            "limits": _LIMITS.digest(),
            "spec": spec,
            "records": f"made-up {profile.records} records",
        }
        manifest = Manifest(seed=1, inputs=inputs, schedule=tuple(r.key for r in records))
        found[profile] = CellFiles(manifest, records)
    return found


def _models() -> tuple[ModelTable, PriceTable]:
    models = tuple(
        ModelConfig(key=name, family=Family.GPT, route=Route.OPENAI, model_id=name)
        for name in (CAREFUL, HASTY)
    )
    rates = Rates(input=Decimal(1), cache_read=Decimal("0.1"), output=Decimal(10))
    prices = tuple(
        Price(
            route=m.route,
            model_id=m.model_id,
            source="made up",
            checked=date(2026, 1, 1),
            rates=rates,
        )
        for m in models
    )
    return ModelTable(model=models), PriceTable(price=prices)


def build() -> GradedStudy:
    """Through the same checks, grader and report code as a real study."""
    asked, private = questions(), keys()
    if problems := check(asked, private, _LIMITS, whole=False).problems:
        raise ValueError("\n".join(problems))
    cells = _cells(asked)
    rows, grading = grade_study(STUDY, asked, private, cells)
    models, prices = _models()
    return build_graded(
        questions=asked, grading=grading, rows=rows, cells=cells, models=models, prices=prices
    )


def _table(rows: Sequence[Sequence[str]]) -> str:
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in rows
    )


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m rest_gauntlet.legacy demo")
    parser.add_argument("--out", type=Path, help="where to write the report")
    args = parser.parse_args(arguments)
    study = build()
    answers = {item.case_id: item.keys for item in keys()}
    endings = {attempt: study.ending(run) for attempt, run in study.current().items()}
    for question in study.questions.questions:
        name = question.case.id
        print(f"\n{question.role}: {question.case.question}")
        rows = [["", *(profile.capitalize() for profile in Profile)]]
        rows.append(["right answer", *(_show(answers[name][p].expected) for p in Profile)])
        for agent in (CAREFUL, HASTY):
            mine = {a.condition.profile: e for a, e in endings.items() if a[1:3] == (agent, name)}
            rows.append([agent, *(mine[profile] for profile in Profile)])
        print(_table(rows))
    out = args.out or Path(tempfile.mkdtemp(prefix="rest-gauntlet-demo-"))
    write_report(study, out)
    print(f"\nEverything above is made up. The full report is {out / 'report.md'}")
    return 0


def _show(answer: FinalAnswer) -> str:
    return str(answer.value) if isinstance(answer, Answered) else answer.status
