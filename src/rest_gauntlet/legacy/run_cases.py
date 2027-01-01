"""Loads the public question files of Part 2. Never touches a key, and never imports key code.

A Part 2 file is YAML with one key, `cases`, which holds a list of PairedCase.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import yaml
from pydantic import Field

from rest_gauntlet.contracts._base import Contract

from .cases import PairedCase


class _File(Contract):
    cases: tuple[PairedCase, ...] = Field(min_length=1)


def load_paired_cases(path: Path) -> tuple[PairedCase, ...]:
    """In file order. Raises ValueError if the file is malformed or holds anything else."""
    cases = _File.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).cases
    counts = Counter(paired.case.id for paired in cases)
    if twice := sorted(name for name, count in counts.items() if count > 1):
        raise ValueError(f"{path}: these question IDs appear twice: {', '.join(twice)}")
    return cases


def paired_digest(cases: Iterable[PairedCase]) -> str:
    """Covers the questions, pairs, strata, groups and expected exposures, in file order."""
    text = json.dumps([paired.model_dump_json() for paired in cases])
    return hashlib.sha256(text.encode()).hexdigest()
