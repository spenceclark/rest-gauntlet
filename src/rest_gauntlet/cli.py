import argparse
import asyncio
from datetime import date
from pathlib import Path

from pydantic_ai.messages import ToolCallPart

from rest_gauntlet.contracts import (
    AnswerKind,
    Case,
    Category,
    Limits,
    RunOutcome,
    ScalarSpec,
    Split,
)
from rest_gauntlet.doctor import run_checks
from rest_gauntlet.effort import Bucket, EffortEntry, append_entry
from rest_gauntlet.stubs import (
    STUB_MODEL,
    StubRunLoop,
    StubStrategy,
    scripted_model,
    stub_gateway_factory,
    stub_spec,
)


def _doctor() -> int:
    checks = run_checks()
    for check in checks:
        print(f"{'ok  ' if check.ok else 'FAIL'}  {check.name}: {check.detail}")
    return 0 if all(check.ok for check in checks) else 1


def _fake_run(limits_path: Path) -> int:
    limits = Limits.load(limits_path)
    case = Case(
        id="stub-001",
        split=Split.DEV,
        category=Category.AGGREGATION,
        template_id="stub",
        question="How many units of part W-1 are physically in stock?",
        answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
    )
    model = scripted_model(
        [
            ToolCallPart("api_get", {"path": "/api/part/", "query": {"limit": 10}}),
            ToolCallPart("api_get", {"path": "/api/stock/", "query": {"part": 1, "limit": 10}}),
            '{"status": "answered", "value": 12}',
        ]
    )
    loop = StubRunLoop(
        model=model, gateways=stub_gateway_factory(limits), spec=stub_spec(), limits=limits
    )
    record = asyncio.run(loop.run(case=case, strategy=StubStrategy(), model=STUB_MODEL, attempt=1))
    print(record.model_dump_json(indent=2))
    return 0 if record.outcome is RunOutcome.COMPLETED else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="rest-gauntlet")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check tools and API keys on this computer")
    fake = commands.add_parser("fake-run", help="one run against the stub API and stub model")
    fake.add_argument("--limits", type=Path, default=Path("config/limits.toml"))
    effort = commands.add_parser("effort", help="add an entry to the effort log")
    effort.add_argument("--log", type=Path, default=Path("effort/log.csv"))
    effort.add_argument("--date", type=date.fromisoformat, default=date.today())
    effort.add_argument("--phase", required=True)
    effort.add_argument("--bucket", type=Bucket, choices=list(Bucket), required=True)
    effort.add_argument("--hands-on-minutes", type=int, default=0)
    effort.add_argument("--agent-minutes", type=int, default=0)
    effort.add_argument("--changed-lines", type=int, default=0)
    effort.add_argument("--manual-corrections", type=int, default=0)
    effort.add_argument("--note", default="")
    args = vars(parser.parse_args())
    match args.pop("command"):
        case "doctor":
            return _doctor()
        case "fake-run":
            return _fake_run(args["limits"])
        case _:
            append_entry(args.pop("log"), EffortEntry.model_validate(args))
            return 0
