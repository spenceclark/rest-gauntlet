"""`check-cases`: whether a question set and its keys follow the design, before any model runs.

Everything here is offline. It cannot tell whether an answer is true: authors and reviewers check
that with SQL and HTTP on both copies.
"""

import argparse
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from rest_gauntlet.contracts import (
    Answered,
    ClarificationReason,
    Limits,
    NeedsClarification,
    Split,
    Unavailable,
)
from rest_gauntlet.evaluation.cases import case_problems

from .analysis.answers import answer_problems, keys_digest, load_profile_keys, sealed_digest
from .analysis.questions import QuestionSet, load_questions
from .cases import PairedCase, ProfileKeys, Role, Stratum, Transition
from .profiles import Profile

SIZES = {Split.DEV: 8, Split.SCORED: 40}
"""Pairs in each split. Every pair has two questions."""
SEALED_PAIRS = 8
"""In each stratum of the sealed set. The development set needs at least one."""

# Their answers change from one day to the next, and keys and runs are days apart.
_TIME = re.compile(
    r"overdue|expired|stale|\btoday\b|\bnow\b|\bcurrently\b|current_date|current_timestamp|"
    r"\b(?:this|last|next|past) (?:day|week|month|quarter|year)\b|\byesterday\b|\btomorrow\b",
    re.IGNORECASE,
)
_PROFILE = re.compile(rf"\b(?:{'|'.join(Profile)})\b", re.IGNORECASE)


@dataclass(frozen=True)
class Checked:
    problems: tuple[str, ...]
    """Any of these means that the set must not be used."""
    warnings: tuple[str, ...]
    """For a person to look at."""


def check(
    questions: QuestionSet,
    keys: Sequence[ProfileKeys],
    limits: Limits,
    others: Iterable[QuestionSet] = (),
    *,
    whole: bool = True,
) -> Checked:
    """`others` are the sets that must share nothing with this one. A part of a set is not
    `whole`, and is not checked for size and balance."""
    problems = answer_problems(questions, keys)
    for case in questions.cases:
        # Part 1's checks on one question, without its checks on the size of a set.
        own = case_problems([case])
        problems += [problem for problem in own if problem.startswith(f"{case.id}:")]
    problems += _route_problems(keys, limits)
    if not questions.replay:
        problems += _pair_problems(questions.paired) + _stratum_problems(questions.paired, keys)
        if whole:
            problems += _size_problems(questions.paired) + _answer_mix_problems(keys)
        for other in others:
            problems += _shared_problems(questions, other)
    return Checked(tuple(sorted(set(problems))), tuple(_warnings(questions, keys)))


def _route_problems(keys: Sequence[ProfileKeys], limits: Limits) -> list[str]:
    problems = []
    for item in keys:
        for profile, key in item.keys.items():
            where = f"{profile}: {item.case_id}"
            # Also for an abstention: the requests that show both readings, or the gap.
            if not key.reference_requests:
                problems.append(f"{where}: needs the REST route that shows the answer")
            if len(key.reference_requests) > limits.target_requests:
                problems.append(f"{where}: the route is over the request limit")
            if (key.reference_seconds or 0) > limits.target_seconds:
                problems.append(f"{where}: the route is over the time limit")
        for first, second in (
            (Profile.CLEAN, Profile.LEGACY),
            (Profile.DIRTY, Profile.ENTERPRISE),
        ):
            if item.keys[first].tolerance != item.keys[second].tolerance:
                problems.append(
                    f"{item.case_id}: {first} and {second} have the same records but other "
                    "tolerances"
                )
    return problems


def _pair_problems(paired: Sequence[PairedCase]) -> list[str]:
    problems = []
    pairs: dict[str, list[PairedCase]] = defaultdict(list)
    strata: dict[str, set[Stratum]] = defaultdict(set)
    templates: dict[str, set[str]] = defaultdict(set)
    for item in paired:
        pairs[item.pair_id].append(item)
        strata[item.group_id].add(item.stratum)
        templates[item.case.template_id].add(item.group_id)
    for pair_id, both in pairs.items():
        if sorted(p.role for p in both) != sorted(Role):
            problems.append(f"pair {pair_id}: needs one focal question and one control")
        if len({(p.stratum, p.group_id) for p in both}) > 1:
            problems.append(f"pair {pair_id}: both questions need the same stratum and group")
    problems += [
        f"group {name}: is in more than one stratum, so it cannot be resampled within one"
        for name, found in strata.items()
        if len(found) > 1
    ]
    problems += [
        f"template {name}: is in more than one group, so those scenarios are not independent"
        for name, found in templates.items()
        if len(found) > 1
    ]
    if len({p.case.split for p in paired}) > 1:
        problems.append("a question file must hold questions from exactly one split")
    return problems


def _stratum_problems(paired: Sequence[PairedCase], keys: Sequence[ProfileKeys]) -> list[str]:
    problems = []
    transitions = {item.case_id: item.transition for item in keys}
    for item in paired:
        name = item.case.id
        if item.stratum is Stratum.ROUTINE and item.exposures:
            problems.append(f"{name}: a routine question must not meet a change")
        if (
            item.stratum in (Stratum.INTERFACE, Stratum.RECORDS, Stratum.BOTH)
            and item.role is Role.FOCAL
            and not item.exposures
        ):
            problems.append(f"{name}: name the changes that this question should meet")
        if (
            item.stratum in (Stratum.ROUTINE, Stratum.INTERFACE)
            and transitions.get(name, Transition.STABLE) is not Transition.STABLE
        ):
            problems.append(f"{name}: a {item.stratum} question must use unchanged records")
    return problems


def _size_problems(paired: Sequence[PairedCase]) -> list[str]:
    problems = []
    splits = {p.case.split for p in paired}
    if len(splits) != 1:
        return []  # Reported already.
    split = splits.pop()
    pairs = {p.pair_id: p.stratum for p in paired}
    if split is not Split.SCORED and len(pairs) > SIZES[Split.DEV]:
        # The runner asks for a freeze only if the questions say that they are scored.
        return [
            f"{len(pairs)} pairs are more than a development set has, and a sealed set needs "
            "`split: scored` on every question"
        ]
    if len(pairs) != SIZES[split] or len(paired) != 2 * SIZES[split]:
        problems.append(
            f"there are {len(paired)} questions in {len(pairs)} pairs, not {2 * SIZES[split]} in "
            f"{SIZES[split]}"
        )
    counts = Counter(pairs.values())
    for stratum in Stratum:
        if split is Split.SCORED and counts[stratum] != SEALED_PAIRS:
            problems.append(f"stratum {stratum} has {counts[stratum]} pairs, not {SEALED_PAIRS}")
        elif not counts[stratum]:
            problems.append(f"stratum {stratum} has no pair")
    return problems


def _answer_mix_problems(keys: Sequence[ProfileKeys]) -> list[str]:
    expected = [key.expected for item in keys for key in item.keys.values()]
    asked = {e.reason for e in expected if isinstance(e, NeedsClarification)}
    problems = [f"no answer is {reason}" for reason in ClarificationReason if reason not in asked]
    if not any(isinstance(e, Unavailable) for e in expected):
        problems.append("no answer is unavailable")
    if not any(isinstance(e, Answered) for e in expected):
        problems.append("no question can be answered")
    return problems


def _shared_problems(questions: QuestionSet, other: QuestionSet) -> list[str]:
    problems = []
    for what, mine, theirs in (
        ("question", {c.id for c in questions.cases}, {c.id for c in other.cases}),
        (
            "template",
            {c.template_id for c in questions.cases},
            {c.template_id for c in other.cases},
        ),
        ("wording", _wordings(questions).keys(), _wordings(other).keys()),
        (
            "group",
            {q.group_id for q in questions.questions},
            {q.group_id for q in other.questions},
        ),
        ("pair", {q.pair_id for q in questions.questions}, {q.pair_id for q in other.questions}),
    ):
        names = _wordings(questions) if what == "wording" else {}
        problems += [
            f"{what} {names.get(name, name)} is used in another set" for name in mine & theirs
        ]
    return problems


def _wordings(questions: QuestionSet) -> Mapping[str, str]:
    """Each wording, whatever its spacing and case, with its question's ID."""
    return {" ".join(c.question.lower().split()): c.id for c in questions.cases}


def _warnings(questions: QuestionSet, keys: Sequence[ProfileKeys]) -> list[str]:
    warnings = []
    for case in questions.cases:
        if found := _TIME.search(case.question):
            warnings.append(f"{case.id}: the question may depend on the date: {found[0]!r}")
        if found := _PROFILE.search(case.question):
            warnings.append(f"{case.id}: the question has the name of a profile: {found[0]!r}")
    for item in keys:
        for profile, key in item.keys.items():
            where = f"{profile}: {item.case_id}"
            if found := _TIME.search(key.sql or ""):
                warnings.append(f"{where}: the SQL may depend on the date: {found[0]!r}")
            route = " ".join(
                f"{r.path} {' '.join(f'{k}={v}' for k, v in r.query.items())}"
                for r in key.reference_requests
            )
            if found := _TIME.search(route):
                warnings.append(f"{where}: the route may depend on the date: {found[0]!r}")
            if not key.sql:
                warnings.append(f"{where}: no SQL shows why there is no answer")
            if key.reference_seconds is None:
                warnings.append(f"{where}: the route was not timed")
    by_pair: dict[str, list[str]] = defaultdict(list)
    for p in questions.paired:
        if p.stratum is Stratum.INTERPRETATION:
            by_pair[p.pair_id].append(p.case.id)
    answerable = {i.case_id for i in keys if isinstance(i.keys[Profile.CLEAN].expected, Answered)}
    warnings += [
        f"pair {pair_id}: an interpretation pair should have a question with an answer"
        for pair_id, ids in by_pair.items()
        if not answerable & set(ids)
    ]
    return warnings


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m rest_gauntlet.legacy check-cases")
    parser.add_argument("--cases", type=Path, required=True, help="the public question file")
    parser.add_argument("--keys", type=Path, required=True, help="the private key file")
    parser.add_argument(
        "--other", type=Path, action="append", default=[], help="a set that must share nothing"
    )
    parser.add_argument("--limits", type=Path, default=Path("config/limits.toml"))
    args = parser.parse_args(arguments)
    questions, keys = load_questions(args.cases), load_profile_keys(args.keys)
    found = check(questions, keys, Limits.load(args.limits), map(load_questions, args.other))
    for warning in found.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    for problem in found.problems:
        print(problem, file=sys.stderr)
    if found.problems:
        return 1
    moves = Counter(item.transition for item in keys)
    print(f"{len(questions.questions)} questions, {len(found.warnings)} warnings")
    print("transitions: " + ", ".join(f"{moves[t]} {t}" for t in Transition))
    print(f"questions sha256 {questions.digest}")
    print(f"keys sha256 {keys_digest(keys)}")
    print(f"questions and keys sha256 {sealed_digest(questions, keys)}")
    return 0
