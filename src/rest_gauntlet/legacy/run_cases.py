"""Loads the public question files of Part 2. Never touches a key, and never imports key code.

A Part 2 file is YAML with one key, `cases`, which holds a list of PairedCase.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import Field

from rest_gauntlet.benchmark.setup import ROOT
from rest_gauntlet.contracts import Case, Split
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.evaluation.cases import load_cases

from .cases import PairedCase

PUBLISHED = ROOT / "cases/sealed/cases.yaml"
"""Part 1's scored questions, published after its run."""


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


@dataclass(frozen=True)
class Question:
    """What the schedule and the exposure check need to know about one question."""

    case: Case
    scenario: str
    """Questions that share one are kept apart in the schedule."""
    kind: str = "all"
    """Each kind gets every order of the profiles equally often."""
    exposures: tuple[str, ...] = ()


def paired_questions(cases: Iterable[PairedCase]) -> tuple[Question, ...]:
    return tuple(Question(p.case, p.group_id, f"{p.stratum}/{p.role}", p.exposures) for p in cases)


def plain_questions(cases: Iterable[Case]) -> tuple[Question, ...]:
    return tuple(Question(case, case.id) for case in cases)


def sealed_cases(cases: Iterable[Case], published: Path = PUBLISHED) -> list[str]:
    """IDs of the questions that may only run after a freeze.

    Part 1's scored questions are public now, so an exact copy of one is development material.
    """
    scored = [case for case in cases if case.split is Split.SCORED]
    public = set(map(_text, load_cases(published))) if scored else set()
    return [case.id for case in scored if _text(case) not in public]


def _text(case: Case) -> str:
    return case.model_dump_json()
