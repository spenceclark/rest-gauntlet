"""Loads the public question file. This module never touches expected answers.

Part 2's file is YAML with one list, `cases`, of `PairedCase`. Part 1's files load too, for the
replay of its questions. Those have no pairs, so each is a scenario of its own.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

from rest_gauntlet.contracts import Case
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.evaluation.cases import load_cases

from ..cases import PairedCase, Role

REPLAY = "replay"


class PairedFile(Contract):
    cases: tuple[PairedCase, ...]


@dataclass(frozen=True)
class Question:
    """A question and its place in the design."""

    case: Case
    pair_id: str
    group_id: str
    stratum: str
    role: Role | None
    """None in the replay."""


@dataclass(frozen=True)
class QuestionSet:
    questions: tuple[Question, ...]
    paired: tuple[PairedCase, ...]
    """Empty in the replay."""
    digest: str

    @property
    def replay(self) -> bool:
        return not self.paired

    @property
    def cases(self) -> tuple[Case, ...]:
        """In file order, as the run manifests hash them."""
        return tuple(q.case for q in self.questions)

    @property
    def by_id(self) -> Mapping[str, Question]:
        return {q.case.id: q for q in self.questions}


def load_paired_cases(path: Path) -> tuple[PairedCase, ...]:
    """Raises ValueError if the file is malformed or holds anything but questions."""
    return PairedFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).cases


def load_questions(path: Path) -> QuestionSet:
    """Either kind of file. Only Part 1's rows have `inputs`."""
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    rows = content.get("cases") if isinstance(content, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{path}: needs a list of cases")
    if any(isinstance(row, dict) and "inputs" in row for row in rows):
        return replay_set(load_cases(path))
    return paired_set(load_paired_cases(path))


def paired_set(paired: Sequence[PairedCase]) -> QuestionSet:
    _no_repeats(p.case for p in paired)
    questions = tuple(Question(p.case, p.pair_id, p.group_id, p.stratum, p.role) for p in paired)
    return QuestionSet(questions, tuple(paired), paired_digest(paired))


def replay_set(cases: Sequence[Case]) -> QuestionSet:
    _no_repeats(cases)
    questions = tuple(Question(c, c.id, c.id, REPLAY, None) for c in cases)
    return QuestionSet(questions, (), content_digest(cases))


def paired_digest(paired: Iterable[PairedCase]) -> str:
    """Covers the pairs, strata, groups and exposures too, and not the order in the file."""
    return content_digest(sorted(paired, key=lambda p: p.case.id))


def content_digest(items: Iterable[Contract]) -> str:
    content = [item.model_dump(mode="json") for item in items]
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _no_repeats(cases: Iterable[Case]) -> None:
    if twice := [i for i, n in Counter(case.id for case in cases).items() if n > 1]:
        raise ValueError(f"question {twice[0]} appears more than once")
