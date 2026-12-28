"""Load and check the public case file. This module never touches expected answers.

The file is a Pydantic Evals dataset without expected outputs, so the harness can load it
in the same process as an agent.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

from pydantic_evals import Dataset

from rest_gauntlet.contracts import AnswerKind, Case, Category, FinalAnswer, ListSpec, Split
from rest_gauntlet.runner import Manifest

SCORED_COUNTS = {
    Category.LOOKUP: 6,
    Category.AMBIGUOUS: 6,
    Category.RELATIONSHIPS: 8,
    Category.PAGINATION: 6,
    Category.AGGREGATION: 6,
    Category.MIXED: 4,
    Category.UNANSWERABLE: 4,
}
DEV_TOTAL = 10


def load_cases(path: Path) -> tuple[Case, ...]:
    """Raises ValueError if the file is malformed or holds anything but questions."""
    dataset = Dataset[Case, FinalAnswer, None].from_file(path)
    if dataset.evaluators or dataset.report_evaluators:
        raise ValueError(f"{path}: a case file must not hold evaluators")
    for row in dataset.cases:
        if row.expected_output is not None or row.evaluators:
            raise ValueError(f"{path}: {row.name}: expected answers belong in the key file")
        if row.name != row.inputs.id:
            raise ValueError(f"{path}: name {row.name!r} does not match id {row.inputs.id!r}")
    return tuple(row.inputs for row in dataset.cases)


def cases_digest(cases: Iterable[Case]) -> str:
    """What a schedule's manifest stores to identify its questions, in file order."""
    return hashlib.sha256(json.dumps([c.model_dump_json() for c in cases]).encode()).hexdigest()


def check_used(cases: Sequence[Case], manifest: Manifest) -> None:
    """Raises ValueError if the schedule ran with other questions, or other versions of them.

    `cases` may hold more than the schedule used. A manifest without a digest is not checked. A
    change to a key alone does not show here.
    """
    used = {key.case_id for key in manifest.schedule}
    stored = manifest.inputs.get("cases")
    if stored and cases_digest(c for c in cases if c.id in used) != stored:
        raise ValueError(
            "these runs used a different version of the questions. Use the case and key files "
            "from the commit they ran on"
        )


def case_problems(cases: Sequence[Case], other_templates: Iterable[str] = ()) -> list[str]:
    """Problems with one split's cases. `other_templates` are the other split's template IDs."""
    problems = []
    splits = {case.split for case in cases}
    if len(splits) != 1:
        problems.append("a case file must hold cases from exactly one split")
    counts = Counter(case.category for case in cases)
    if splits == {Split.SCORED}:
        problems += [
            f"category {category} has {counts[category]} cases, not {wanted}"
            for category, wanted in SCORED_COUNTS.items()
            if counts[category] != wanted
        ]
    if splits == {Split.DEV}:
        if len(cases) != DEV_TOTAL:
            problems.append(f"there are {len(cases)} development cases, not {DEV_TOTAL}")
        problems += [f"category {c} has no development case" for c in Category if not counts[c]]
    shared = {case.template_id for case in cases} & set(other_templates)
    problems += [f"template {name} is used in both splits" for name in sorted(shared)]
    for case in cases:
        if _needs_note(case) and not case.answer_format.note:
            problems.append(
                f"{case.id}: the format needs a note giving the rounding rule (decimals and money) "
                "or the ordering, tie and length rules (rankings)"
            )
    return problems


def _needs_note(case: Case) -> bool:
    spec = case.answer_format
    if isinstance(spec, ListSpec):
        kinds = {f.kind for f in spec.fields} if spec.fields else {spec.kind}
        ordered = spec.ordered
    else:
        kinds, ordered = {spec.kind}, False
    return ordered or bool(kinds & {AnswerKind.DECIMAL, AnswerKind.MONEY})
