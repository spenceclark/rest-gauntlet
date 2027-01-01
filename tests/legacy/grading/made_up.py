"""Made-up question sets and studies. No real question, answer or changed row is used."""

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from analysis.synthetic import LIMITS, MODELS, PRICES, START, event, usage

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    CaseKey,
    Category,
    ClarificationReason,
    FinalAnswer,
    NeedsClarification,
    ReferenceRequest,
    RunKey,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Split,
    StrategyId,
    Unavailable,
    UnavailableReason,
)
from rest_gauntlet.evaluation.cases import cases_digest
from rest_gauntlet.legacy.analysis.data import CellFiles, GradedStudy, build_graded
from rest_gauntlet.legacy.analysis.questions import QuestionSet, paired_set
from rest_gauntlet.legacy.cases import PairedCase, ProfileKeys, Role, Stratum, Transition
from rest_gauntlet.legacy.grading import grade_study
from rest_gauntlet.legacy.profiles import Profile, Records
from rest_gauntlet.legacy.study import cell_directory
from rest_gauntlet.runner import Manifest

RIGHT, WRONG, OTHER = Answered(value=1), Answered(value=2), Answered(value=3)
TERM = NeedsClarification(reason=ClarificationReason.AMBIGUOUS_TERM)
WHICH = NeedsClarification(reason=ClarificationReason.AMBIGUOUS_IDENTIFIER)
MISSING = Unavailable(reason=UnavailableReason.INFORMATION_UNAVAILABLE)
MODEL_KEYS = tuple(model.key for model in MODELS.model)


def paired(case_id: str, pair: str, role: Role, stratum: Stratum, **changes: Any) -> PairedCase:
    needs_change = role is Role.FOCAL and stratum in ("interface", "records", "both")
    case = Case(
        id=case_id,
        split=changes.pop("split", Split.DEV),
        category=Category.LOOKUP,
        template_id=changes.pop("template", pair),
        question=changes.pop("question", f"Made up number {case_id}?"),
        answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
    )
    values: dict[str, Any] = {
        "case": case,
        "pair_id": pair,
        "role": role,
        "stratum": stratum,
        "group_id": pair,
        "exposures": ("made-up-change",) if needs_change else (),
    }
    return PairedCase(**(values | changes))


def keys_for(case_id: str, before: FinalAnswer, after: FinalAnswer, **fields: Any) -> ProfileKeys:
    if before == after:
        moved = Transition.STABLE
    elif isinstance(before, Answered) and isinstance(after, Answered):
        moved = Transition.VALUE
    else:
        moved = Transition.STATUS
    known: dict[str, Any] = {
        "sql": "select 1",
        "reference_requests": (ReferenceRequest(path="/api/part/"),),
        "reference_seconds": 0.1,
    }
    return ProfileKeys(
        case_id=case_id,
        transition=moved,
        keys={
            p: CaseKey(
                case_id=case_id,
                expected=before if p.records is Records.ORIGINAL else after,
                **(known | fields),
            )
            for p in Profile
        },
        evidence="made up",
    )


def whole_set(
    pairs_in_each: Mapping[Stratum, int], split: Split = Split.DEV
) -> tuple[list[PairedCase], list[ProfileKeys]]:
    """Valid in every way. The keys cover each status and each transition."""
    answers: dict[Stratum, tuple[FinalAnswer, FinalAnswer]] = {
        Stratum.ROUTINE: (RIGHT, RIGHT),
        Stratum.INTERFACE: (RIGHT, RIGHT),
        Stratum.RECORDS: (RIGHT, MISSING),
        Stratum.BOTH: (RIGHT, WHICH),
        Stratum.INTERPRETATION: (TERM, TERM),
    }
    questions, keys = [], []
    for stratum, count in pairs_in_each.items():
        for number in range(count):
            pair = f"{stratum}-{number}"
            for role in Role:
                name = f"{pair}-{role}"
                questions.append(paired(name, pair, role, stratum, split=split))
                before, after = answers[stratum] if role is Role.FOCAL else (RIGHT, RIGHT)
                keys.append(keys_for(name, before, after))
    return questions, keys


DEV_SIZES = dict(zip(Stratum, (1, 2, 2, 2, 1), strict=True))

type Answers = Callable[[Profile, StrategyId, str, str, int], FinalAnswer | RunOutcome | None]
"""By profile, strategy, model, question and attempt. None leaves no record."""


def cells(
    questions: QuestionSet,
    answers: Answers,
    *,
    models: Sequence[str] = MODEL_KEYS,
    attempts: int = 1,
    strategies: Mapping[Profile, Sequence[StrategyId]] | None = None,
) -> dict[Profile, CellFiles]:
    found = {}
    for profile in Profile:
        schedule, records = [], []
        for strategy in (strategies or {}).get(profile, (StrategyId.E,)):
            for model in models:
                for case in questions.cases:
                    for attempt in range(1, attempts + 1):
                        key = RunKey(
                            case_id=case.id, strategy=strategy, model=model, attempt=attempt
                        )
                        schedule.append(key)
                        given = answers(profile, strategy, model, case.id, attempt)
                        if given is not None:
                            records.append(record(profile, key, given))
        inputs = {
            "cases": cases_digest(questions.cases),
            "limits": LIMITS.digest(),
            "spec": f"{profile.contract} document",
            "fixture": f"{profile.records} records",
        }
        manifest = Manifest(seed=1, inputs=inputs, schedule=tuple(schedule))
        found[profile] = CellFiles(manifest, tuple(records))
    return found


def record(
    profile: Profile, key: RunKey, given: FinalAnswer | RunOutcome, **changes: Any
) -> RunRecord:
    outcome = given if isinstance(given, RunOutcome) else RunOutcome.COMPLETED
    values: dict[str, Any] = {
        "record_id": f"{profile}-{key}".replace("/", "-"),
        "key": key,
        "started_at": START,
        "finished_at": START + timedelta(seconds=10),
        "outcome": outcome,
        "answer": None if isinstance(given, RunOutcome) else given,
        "usage": (usage(),),
        "gateway_events": (event(body_bytes=2000),),
        "limits_sha256": LIMITS.digest(),
        "spec_sha256": f"{profile.contract} document",
    }
    return RunRecord(**(values | changes))


def graded(
    questions: QuestionSet,
    keys: Sequence[ProfileKeys],
    files: Mapping[Profile, CellFiles],
    **extra: Any,
) -> GradedStudy:
    rows, grading = grade_study("made-up", questions, keys, files)
    return build_graded(
        questions=questions,
        grading=grading,
        rows=rows,
        cells=files,
        models=MODELS,
        prices=PRICES,
        **extra,
    )


def expected_answers(keys: Sequence[ProfileKeys]) -> Answers:
    """An agent that is always right."""
    by_id = {item.case_id: item for item in keys}
    return lambda profile, strategy, model, case_id, attempt: by_id[case_id].keys[profile].expected


def write_study(
    home: Path, study: str, files: Mapping[Profile, CellFiles], journal: Mapping[str, Decimal]
) -> None:
    """Laid out as the runner leaves it."""
    for profile, cell in files.items():
        directory = cell_directory(study, profile, home)
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_text(cell.manifest.model_dump_json(), "utf-8")
        lines = "".join(f"{r.model_dump_json()}\n" for r in cell.records)
        (directory / "records.jsonl").write_text(lines, "utf-8")
    entries = [
        {"event": "reserved", "run": f"{study}/{name}", "request": name, "usd": str(usd)}
        for name, usd in journal.items()
    ]
    text = "".join(f"{json.dumps(entry)}\n" for entry in entries)
    (home / "spend.jsonl").write_text(text, "utf-8")


def write_set(
    directory: Path, questions: Sequence[PairedCase], keys: Sequence[ProfileKeys]
) -> tuple[Path, Path]:
    public, private = directory / "cases.yaml", directory / "keys.yaml"
    for path, name, items in ((public, "cases", questions), (private, "keys", keys)):
        content = {name: [item.model_dump(mode="json") for item in items]}
        path.write_text(yaml.safe_dump(content), "utf-8")
    return public, private


def dev_set() -> tuple[QuestionSet, list[ProfileKeys]]:
    questions, keys = whole_set(DEV_SIZES)
    return paired_set(questions), keys
