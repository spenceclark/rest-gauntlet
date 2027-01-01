"""Loads the private key file. Never import this where an agent is served."""

import hashlib
from collections.abc import Iterable, Sequence
from pathlib import Path

import yaml

from rest_gauntlet.contracts import Answered, Case, CaseKey, Category
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.evaluation.keys import key_problems

from ..cases import ProfileKeys, grader_case
from ..profiles import Profile
from .questions import QuestionSet, content_digest


class ProfileKeyFile(Contract):
    keys: tuple[ProfileKeys, ...]


def load_profile_keys(path: Path) -> tuple[ProfileKeys, ...]:
    return ProfileKeyFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).keys


def keys_digest(keys: Iterable[ProfileKeys]) -> str:
    """Not affected by the order in the file."""
    return content_digest(sorted(keys, key=lambda k: k.case_id))


def sealed_digest(questions: QuestionSet, keys: Iterable[ProfileKeys]) -> str:
    """One hash over questions and keys. `freeze` stores it, and `grade` refuses any other."""
    text = f"{questions.digest}\n{keys_digest(keys)}\n"
    return hashlib.sha256(text.encode()).hexdigest()


def graded_cases(questions: QuestionSet, keys: Sequence[CaseKey]) -> list[Case]:
    """Grader-only copies whose category agrees with one profile's keys. Prompts are the same."""
    by_id = {key.case_id: key for key in keys}
    if not questions.replay:
        return [grader_case(p, by_id[p.case.id]) for p in questions.paired]
    return [_replayed(case, by_id[case.id]) for case in questions.cases]


def _replayed(case: Case, key: CaseKey) -> Case:
    """Part 1's own file says which questions had no answer. The changed records may differ."""
    answerable = isinstance(key.expected, Answered)
    if answerable == (case.category is not Category.UNANSWERABLE):
        return case
    # Only whether it is UNANSWERABLE matters to the grader.
    category = Category.MIXED if answerable else Category.UNANSWERABLE
    return case.model_copy(update={"category": category})


def answer_problems(questions: QuestionSet, keys: Sequence[ProfileKeys]) -> list[str]:
    """What would make grading wrong or impossible, in any profile. Empty means safe to grade."""
    asked, given = [c.id for c in questions.cases], [k.case_id for k in keys]
    problems = [f"{i}: more than one set of keys" for i in set(given) if given.count(i) > 1]
    problems += [f"{i}: no keys" for i in set(asked) - set(given)]
    problems += [f"{i}: keys for no such question" for i in set(given) - set(asked)]
    if problems:
        return sorted(problems)
    for profile in Profile:
        mine = [k.keys[profile] for k in keys]
        cases = graded_cases(questions, mine)
        problems += [f"{profile}: {problem}" for problem in key_problems(cases, mine)]
        problems += [
            f"{profile}: {copy.id}: the grader's copy has another prompt"
            for copy, case in zip(cases, questions.cases, strict=True)
            if copy.prompt() != case.prompt()
        ]
    return problems
