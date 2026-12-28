"""Grade stored run records again. No model or API calls."""

from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

from pydantic import ValidationError

from rest_gauntlet.contracts import Case, CaseKey, RunOutcome, RunRecord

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
    """One grade per record, in a fixed order whatever order the records come in.

    Exactly one grade for each RunKey has no `superseded_by`. That one is the score.
    """
    if problems := key_problems(cases, keys):
        raise ValueError("\n".join(problems))
    cases_by_id = {case.id: case for case in cases}
    keys_by_id = {key.case_id: key for key in keys}
    grades: dict[str, Grade] = {}
    records = list(records)
    replaced_by = _replacements(records)
    for record in records:
        case_id = record.key.case_id
        if case_id not in cases_by_id:
            raise ValueError(f"record {record.record_id} is for an unknown case: {case_id}")
        result = grade(cases_by_id[case_id], keys_by_id[case_id], record)
        grades[record.record_id] = result.model_copy(
            update={"superseded_by": replaced_by.get(record.record_id)}
        )
    return sorted(
        grades.values(),
        key=lambda g: (g.key.case_id, g.key.strategy, g.key.model, g.key.attempt, g.record_id),
    )


def _replacements(records: Sequence[RunRecord]) -> dict[str, str]:
    """Map each replaced record to its replacement. Only an outage may be replaced."""
    by_id = {record.record_id: record for record in records}
    if len(by_id) != len(records):
        twice = [i for i, n in Counter(r.record_id for r in records).items() if n > 1]
        raise ValueError(f"record {twice[0]} appears twice")
    replaced_by: dict[str, str] = {}
    for record in records:
        if record.replaces is None:
            continue
        old = by_id.get(record.replaces)
        if old is None:
            raise ValueError(f"record {record.record_id} replaces a missing record")
        if old.key != record.key or old.outcome is not RunOutcome.INFRASTRUCTURE_ERROR:
            raise ValueError(
                f"record {record.record_id} may only replace an outage of the same attempt"
            )
        if old.record_id in replaced_by:
            raise ValueError(f"record {old.record_id} is replaced twice")
        replaced_by[old.record_id] = record.record_id
    current = Counter(r.key for r in records if r.record_id not in replaced_by)
    for key in {record.key for record in records}:
        if current[key] != 1:
            raise ValueError(f"{key} has {current[key]} current records, not 1")
    return replaced_by


def to_jsonl(grades: Iterable[Grade]) -> str:
    return "".join(f"{item.model_dump_json()}\n" for item in grades)
