"""Grade stored run records again. No model or API calls."""

from collections.abc import Iterable, Sequence
from pathlib import Path

from pydantic import ValidationError

from rest_gauntlet.contracts import Case, CaseKey, RunRecord

from .grading import Grade, grade
from .keys import key_problems


def read_records(paths: Iterable[Path]) -> list[RunRecord]:
    """Read JSON Lines files with one RunRecord on each line."""
    records = []
    for path in paths:
        with path.open(encoding="utf-8") as file:
            for number, line in enumerate(file, 1):
                if line.strip():
                    try:
                        records.append(RunRecord.model_validate_json(line))
                    except ValidationError as error:
                        raise ValueError(f"{path}:{number}: {error}") from error
    return records


def regrade(
    cases: Sequence[Case], keys: Sequence[CaseKey], records: Iterable[RunRecord]
) -> list[Grade]:
    """One grade per record, in a fixed order whatever order the records come in."""
    if problems := key_problems(cases, keys):
        raise ValueError("\n".join(problems))
    cases_by_id = {case.id: case for case in cases}
    keys_by_id = {key.case_id: key for key in keys}
    grades: dict[str, Grade] = {}
    for record in records:
        case_id = record.key.case_id
        if case_id not in cases_by_id:
            raise ValueError(f"record {record.record_id} is for an unknown case: {case_id}")
        if record.record_id in grades:
            raise ValueError(f"record {record.record_id} appears twice")
        grades[record.record_id] = grade(cases_by_id[case_id], keys_by_id[case_id], record)
    return sorted(
        grades.values(),
        key=lambda g: (g.key.case_id, g.key.strategy, g.key.model, g.key.attempt, g.record_id),
    )


def to_jsonl(grades: Iterable[Grade]) -> str:
    return "".join(f"{item.model_dump_json()}\n" for item in grades)
