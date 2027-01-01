"""A seeded sample of runs for a person to read, with the model's identity hidden.

`write_packet` makes one file for each run, a sheet to fill in and, apart from both, the list of
which model each was. The files hold questions and API responses, so they stay out of git.
"""

import csv
import json
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ..cases import Role
from .data import GradedStudy
from .estimates import CLEAN, ENTERPRISE, Attempt

SEED = 20270101
SHEET, KEY = "review.csv", "review-models.csv"


class Cause(StrEnum):
    """The first point where a run visibly went wrong, from its trace and not from its result."""

    DISCOVERY = "discovery"
    IDENTITY = "wrong identity"
    SEMANTICS = "status or event semantics"
    PAGES = "missed pages"
    UNITS = "unit conversion"
    MISSING = "missing facts"
    CONFLICT = "conflicting evidence"
    HARNESS = "harness fault"
    UNRESOLVED = "unresolved"
    NONE = "no divergence"


class Sample(StrEnum):
    REGRESSION = "regression"
    IMPROVEMENT = "improvement"
    CONTROL = "control"


@dataclass(frozen=True)
class Picked:
    sample: Sample
    attempt: Attempt
    """Its condition is Enterprise. The Clean attempt with the same number is beside it."""


def pick(study: GradedStudy, each: int) -> list[Picked]:
    """Up to `each` of every kind, in a random order."""
    scores = study.scores()
    roles = {q.case.id: q.role for q in study.questions.questions}
    kinds: dict[Sample, list[Attempt]] = {sample: [] for sample in Sample}
    for attempt in sorted(a for a in scores if a.condition == ENTERPRISE):
        before, after = scores.get(attempt._replace(condition=CLEAN)), scores[attempt]
        if before is None or after is None:
            continue
        if before != after:
            kinds[Sample.REGRESSION if before else Sample.IMPROVEMENT].append(attempt)
        elif roles[attempt.case_id] is Role.CONTROL:
            kinds[Sample.CONTROL].append(attempt)
    rng = random.Random(SEED)
    found = [
        Picked(sample, attempt)
        for sample, attempts in kinds.items()
        for attempt in rng.sample(attempts, min(each, len(attempts)))
    ]
    rng.shuffle(found)
    return found


def write_packet(study: GradedStudy, each: int, out: Path) -> int:
    """Refuses to replace a sheet, which may hold somebody's review."""
    if (out / SHEET).exists():
        raise FileExistsError(f"{out / SHEET} exists. Move it away to draw a new sample")
    picked, current = pick(study, each), study.current()
    questions = study.questions.by_id
    out.mkdir(parents=True, exist_ok=True)
    sheet, key = [], []
    for number, item in enumerate(picked, 1):
        name = f"{number:03}"
        runs = {}
        for side, condition in (("clean", CLEAN), ("enterprise", ENTERPRISE)):
            run = current[item.attempt._replace(condition=condition)]
            record = run.record
            runs[side] = {
                "ending": study.ending(run),
                "detail": run.grade.detail,
                "final_text": record.final_text,
                # No usage and no error text, since both name the provider.
                "tool_calls": [c.model_dump(mode="json") for c in record.tool_calls],
                "requests": [
                    {
                        "path": e.path,
                        "query": e.query,
                        "outcome": e.outcome,
                        "status_code": e.status_code,
                        "truncated": e.truncated,
                    }
                    for e in record.gateway_events
                ],
            }
        packet = {"prompt": questions[item.attempt.case_id].case.prompt(), "runs": runs}
        text = json.dumps(packet, indent=1, ensure_ascii=False)
        (out / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        sheet.append([name, item.sample, item.attempt.case_id, "", ""])
        key.append([name, item.attempt.model, item.attempt.number])
    _write(out / SHEET, ("item", "sample", "question", "cause", "note"), sheet)
    _write(out / KEY, ("item", "model", "attempt"), key)
    return len(picked)


def _write(path: Path, header: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def read_causes(out: Path) -> tuple[Counter[tuple[Sample, Cause]], int]:
    """What the sheet says so far, and how many of its rows are still empty."""
    found: Counter[tuple[Sample, Cause]] = Counter()
    empty = 0
    with (out / SHEET).open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            if cause := row["cause"].strip():
                found[Sample(row["sample"]), Cause(cause)] += 1
            else:
                empty += 1
    return found, empty
