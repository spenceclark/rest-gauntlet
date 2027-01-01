"""Made-up questions and a scripted provider for the runner's tests."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
from pydantic import SecretStr
from runner.helpers import (
    ANTHROPIC_TEXT,
    ANTHROPIC_TOOL,
    HAIKU,
    KEYS,
    LIMITS,
    PRICES,
    anthropic_reply,
)
from scripted_agent import USAGE

from rest_gauntlet.contracts import (
    AnswerKind,
    Case,
    Category,
    GatewayFactory,
    Limits,
    RunRecord,
    ScalarSpec,
    Split,
    StrategyId,
)
from rest_gauntlet.legacy.cases import PairedCase, Role, Stratum
from rest_gauntlet.legacy.contract import PassThrough, Translator
from rest_gauntlet.legacy.facade import profile_gateways
from rest_gauntlet.legacy.profiles import ApiContract, Profile, Records
from rest_gauntlet.legacy.run_cases import paired_digest, paired_questions
from rest_gauntlet.legacy.run_execute import Sink, StudyStop, read_cell, run_study
from rest_gauntlet.legacy.run_plan import Options, Stage, StudyPlan
from rest_gauntlet.legacy.study import StudyKey
from rest_gauntlet.runner import ProviderModels
from rest_gauntlet.stubs import StubStrategy, stub_api_transport, stub_spec


def paired_cases(pairs: int, split: Split = Split.DEV) -> tuple[PairedCase, ...]:
    """Pairs take the strata in turn."""
    strata = list(Stratum)
    return tuple(
        PairedCase(
            case=Case(
                id=f"pair-{number}-{role}",
                split=split,
                category=Category.LOOKUP,
                template_id=f"made-up-{number}",
                question=f"How many widgets are in made-up box {number} ({role})?",
                answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
            ),
            pair_id=f"pair-{number}",
            role=role,
            stratum=strata[number % len(strata)],
            group_id=f"group-{number}",
        )
        for number in range(pairs)
        for role in Role
    )


MODELS = {name: HAIKU.model_copy(update={"key": name}) for name in ("first", "second")}
RECORDS = {Records.ORIGINAL: "1" * 64, Records.MODIFIED: "2" * 64}
SPECS = {
    ApiContract.ORIGINAL: stub_spec(),
    ApiContract.LEGACY: replace(stub_spec(), sha256="f" * 64),
}
CAP = Decimal(50)


class StrategyE(StubStrategy):
    """The stub, under the ID that every profile runs."""

    id = StrategyId.E


class Guided(StubStrategy):
    def __init__(self, strategy: StrategyId) -> None:
        self.id = strategy


def plan(pairs: int = 2, **changes: Any) -> StudyPlan:
    """32 runs unless changed: 4 questions, 4 profiles and 2 models."""
    options = Options(
        models=tuple(MODELS), attempts=1, seed=1, concurrency=changes.pop("concurrency", 2)
    ).model_copy(update=changes.pop("options", {}))
    split = changes.pop("split", Split.DEV)
    cases = paired_cases(pairs, split)
    values: dict[str, Any] = {
        "study": "pilot-1",
        "stage": Stage.DEVELOPMENT,
        "questions": paired_questions(cases),
        "options": options,
        "strategies": {
            StrategyId.E: StrategyE(),
            **{s: Guided(s) for s in options.strategies() if s is not StrategyId.E},
        },
        "models": MODELS,
        "prices": PRICES,
        "limits": LIMITS,
        "specs": SPECS,
        "records": RECORDS,
        "extra": {"pairs": paired_digest(cases)},
    }
    return StudyPlan(**{**values, **changes})


class FakeCopies:
    """The real gateway and facade, over the stub API in place of both fixture copies."""

    def __init__(self, translator: Translator | None = None) -> None:
        self.translator = translator or PassThrough()
        self.verified = 0
        self.broken_after: int | None = None

    def verify(self) -> None:
        self.verified += 1
        if self.broken_after is not None and self.verified > self.broken_after:
            raise RuntimeError("the fixture copies are not as recorded")

    def gateways(self, profile: Profile, limits: Limits, trace: Sink | None) -> GatewayFactory:
        return profile_gateways(
            profile,
            limits,
            trace=trace,
            upstream="http://127.0.0.1:9999",
            token=SecretStr("made-up"),
            translator=self.translator,
            transport=stub_api_transport(),
        )


class Provider:
    """Speaks Anthropic's format. Makes one tool call and then answers, in every run."""

    def __init__(self, output_tokens: int = 50) -> None:
        self.requests = 0
        self.down: set[int] = set()
        """Numbers of the requests that fail, counted from 1."""
        self.hang_at: int | None = None
        self.hanging = asyncio.Event()
        self.on_request: Callable[[], None] | None = None
        self._usage = {**USAGE, "output_tokens": output_tokens}

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        number = self.requests
        if self.on_request:
            self.on_request()
        if number == self.hang_at:
            self.hanging.set()
            await asyncio.sleep(60)
        if number in self.down:
            body = {"type": "error", "error": {"type": "authentication_error", "message": "no"}}
            return httpx2.Response(401, json=body)
        answers = len(json.loads(request.content)["messages"]) > 1
        return anthropic_reply(ANTHROPIC_TEXT if answers else ANTHROPIC_TOOL, usage=self._usage)


async def go(
    wanted: StudyPlan,
    home: Path,
    provider: Provider | None = None,
    *,
    environment: FakeCopies | None = None,
    cap: Decimal = CAP,
    **options: Any,
) -> tuple[StudyStop, list[str]]:
    said: list[str] = []
    transport = httpx2.MockTransport(provider or Provider())
    async with ProviderModels(transport=transport, environ=KEYS) as models:
        reason = await run_study(
            wanted,
            models=models,
            environment=environment or FakeCopies(),
            cap=cap,
            home=home,
            say=said.append,
            **options,
        )
    return reason, said


def recorded(home: Path, study: str = "pilot-1") -> dict[StudyKey, list[RunRecord]]:
    found: dict[StudyKey, list[RunRecord]] = {}
    for profile in Profile:
        for record in read_cell(study, profile, home):
            key = StudyKey(study=study, profile=profile, run=record.key)
            found.setdefault(key, []).append(record)
    return found
