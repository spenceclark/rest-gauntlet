"""Loads one graded study for the report. Expected answers are never loaded."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from rest_gauntlet.analysis.data import ModelTable, Run, Study, build_study
from rest_gauntlet.contracts import RunRecord
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.evaluation.grading import Grade, Verdict
from rest_gauntlet.evaluation.regrade import read_records
from rest_gauntlet.runner import Manifest, PriceTable

from ..cases import Transition
from ..profiles import Profile
from ..study import StudyName, cell_directory, study_directory
from .estimates import Attempt, Condition
from .questions import QuestionSet

GRADES = "grades.jsonl"
SUMMARY = "grading.json"

type Status = Literal["answered", "needs_clarification", "unavailable"]


class Ending(StrEnum):
    """What an attempt came to, in the spec's terms."""

    ANSWER = "correct answer"
    CLARIFICATION = "correct clarification"
    UNAVAILABLE = "correct unavailability"
    WRONG = "wrong definite answer"
    UNNECESSARY = "unnecessary abstention"
    WRONG_ABSTENTION = "wrong kind of abstention"
    EXECUTION = "execution failure"
    OUTAGE = "outage"

    @property
    def passed(self) -> bool:
        return self in (Ending.ANSWER, Ending.CLARIFICATION, Ending.UNAVAILABLE)


_ENDINGS = {
    Verdict.CORRECT_ANSWER: Ending.ANSWER,
    Verdict.WRONG_ANSWER: Ending.WRONG,
    Verdict.UNSUPPORTED_ANSWER: Ending.WRONG,
    Verdict.FALSE_ABSTENTION: Ending.UNNECESSARY,
    Verdict.WRONG_ABSTENTION: Ending.WRONG_ABSTENTION,
    Verdict.FORMAT_FAILURE: Ending.EXECUTION,
    Verdict.BUDGET_EXCEEDED: Ending.EXECUTION,
    Verdict.MODEL_ERROR: Ending.EXECUTION,
    Verdict.INFRASTRUCTURE_ERROR: Ending.OUTAGE,
}


class GradedRun(Contract):
    """One line of `grades.jsonl`. Says what kind of answer was right, and not the answer."""

    profile: Profile
    expected: Status
    grade: Grade

    @property
    def ending(self) -> Ending:
        if self.grade.verdict is Verdict.CORRECT_ABSTENTION:
            asked = self.expected == "needs_clarification"
            return Ending.CLARIFICATION if asked else Ending.UNAVAILABLE
        return _ENDINGS[self.grade.verdict]


class Grading(Contract):
    """What the grades were made from."""

    study: StudyName
    questions_sha256: str
    keys_sha256: str
    sealed_sha256: str
    frozen: bool
    """Whether `sealed_sha256` was checked against the study's freeze."""
    unfinished: int
    """Scheduled attempts that had no record."""
    transitions: dict[str, Transition]


@dataclass(frozen=True)
class CellFiles:
    """What the runner leaves in one profile's directory."""

    manifest: Manifest
    records: tuple[RunRecord, ...]


@dataclass(frozen=True)
class GradedStudy:
    questions: QuestionSet
    grading: Grading
    cells: Mapping[Profile, Study]
    graded: Mapping[str, GradedRun]
    """By record_id."""
    journal: Mapping[str, Decimal] = field(default_factory=dict)
    """USD by record_id for this study. Requests of unknown cost stand at their worst case."""
    traces: Mapping[Profile, Sequence[Mapping[str, object]]] = field(default_factory=dict)

    @property
    def models(self) -> list[str]:
        """In the order of the models file."""
        used = {m for study in self.cells.values() for m in study.model_keys}
        return [m for m in next(iter(self.cells.values())).models if m in used]

    @property
    def conditions(self) -> list[Condition]:
        return [Condition(p, s) for p in Profile for s in self.cells[p].strategies]

    def current(self) -> dict[Attempt, Run]:
        """The record that counts for each attempt, whatever its outcome."""
        return {
            _attempt(profile, run): run
            for profile, study in self.cells.items()
            for run in study.runs
            if run.current
        }

    def scores(self) -> dict[Attempt, bool | None]:
        current = self.current()
        scheduled = [
            Attempt(Condition(profile, key.strategy), key.model, key.case_id, key.attempt)
            for profile, study in self.cells.items()
            for key in study.schedule
        ]
        return {
            attempt: run.grade.passed if (run := current.get(attempt)) and run.scored else None
            for attempt in scheduled
        }

    def ending(self, run: Run) -> Ending:
        return self.graded[run.record.record_id].ending


def _attempt(profile: Profile, run: Run) -> Attempt:
    key = run.record.key
    return Attempt(Condition(profile, key.strategy), key.model, key.case_id, key.attempt)


class Freeze(BaseModel):
    """The fields of the runner's `freeze.json` that concern the grades and the report."""

    paired_sha256: str
    sealed_sha256: str
    analysis_plan_sha256: str


def read_freeze(directory: Path) -> Freeze | None:
    path = directory / "freeze.json"
    return Freeze.model_validate_json(path.read_bytes()) if path.exists() else None


def read_cells(study: StudyName, home: Path) -> dict[Profile, CellFiles]:
    found = {}
    for profile in Profile:
        directory = cell_directory(study, profile, home)
        manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
        path = directory / "records.jsonl"
        found[profile] = CellFiles(manifest, tuple(read_records([path])) if path.exists() else ())
    return found


def build_graded(
    *,
    questions: QuestionSet,
    grading: Grading,
    rows: Sequence[GradedRun],
    cells: Mapping[Profile, CellFiles],
    models: ModelTable,
    prices: PriceTable,
    journal: Mapping[str, Decimal] | None = None,
    traces: Mapping[Profile, Sequence[Mapping[str, object]]] | None = None,
) -> GradedStudy:
    """Raises ValueError or LookupError if the inputs do not belong together."""
    if grading.questions_sha256 != questions.digest:
        raise ValueError("the grades are for other questions. Grade the runs again")
    if repeated := [i for i, n in Counter(r.grade.record_id for r in rows).items() if n > 1]:
        raise ValueError(f"record {repeated[0]} is graded more than once")
    return GradedStudy(
        questions=questions,
        grading=grading,
        cells={
            profile: build_study(
                manifests=[cells[profile].manifest],
                records=cells[profile].records,
                grades=[row.grade for row in rows if row.profile is profile],
                cases=questions.cases,
                models=models,
                prices=prices,
            )
            for profile in Profile
        },
        graded={row.grade.record_id: row for row in rows},
        journal=journal or {},
        traces=traces or {},
    )


def load_graded(
    study: StudyName,
    home: Path,
    questions: QuestionSet,
    models: ModelTable,
    prices: PriceTable,
    journal: Mapping[str, Decimal],
) -> GradedStudy:
    directory = study_directory(study, home)
    lines = (directory / GRADES).read_text(encoding="utf-8").splitlines()
    return build_graded(
        questions=questions,
        grading=Grading.model_validate_json((directory / SUMMARY).read_bytes()),
        rows=[GradedRun.model_validate_json(line) for line in lines if line.strip()],
        cells=read_cells(study, home),
        models=models,
        prices=prices,
        journal=journal,
        traces={p: _read_traces(cell_directory(study, p, home)) for p in Profile},
    )


def _read_traces(directory: Path) -> list[Mapping[str, object]]:
    """One for each request. As plain JSON, since nothing here may import the facade.

    A line of the file is one run: its `record_id` and its `traces`. An outage's are here too.
    """
    path = directory / "traces.jsonl"
    if not path.exists():
        return []
    runs = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [trace for run in runs for trace in run["traces"]]
