"""The engineering effort log. Approximate by design."""

import csv
from datetime import date
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from rest_gauntlet.contracts._base import Contract


class Bucket(StrEnum):
    SHARED = "shared"
    DOMAIN = "domain"
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"
    F = "F"


class EffortEntry(Contract):
    date: date
    phase: str = Field(min_length=1)
    bucket: Bucket
    hands_on_minutes: int = Field(ge=0)
    agent_minutes: int = Field(ge=0)
    changed_lines: int = Field(ge=0, description="Excludes generated files and lock files")
    manual_corrections: int = Field(ge=0)
    note: str = ""


def read_log(path: Path) -> list[EffortEntry]:
    with path.open(encoding="utf-8", newline="") as file:
        return [EffortEntry.model_validate(row) for row in csv.DictReader(file)]


def append_entry(path: Path, entry: EffortEntry) -> None:
    fields = list(EffortEntry.model_fields)
    is_new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fields, lineterminator="\n")
        if is_new:
            writer.writeheader()
        writer.writerow(entry.model_dump(mode="json"))
