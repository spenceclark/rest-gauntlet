"""Load and check the private key file. Never import this where an agent is served."""

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml
from pydantic import JsonValue

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    CaseKey,
    Category,
    FormatError,
    ListSpec,
)
from rest_gauntlet.contracts._base import Contract

from .grading import normalise

ALLOWED_PREFIXES = ("/api/part/", "/api/stock/", "/api/order/", "/api/company/")


class KeyFile(Contract):
    keys: tuple[CaseKey, ...]


def load_keys(path: Path) -> tuple[CaseKey, ...]:
    return KeyFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).keys


def digest(cases: Sequence[Case], keys: Sequence[CaseKey]) -> str:
    """Identifies the content of a case set, whatever its file layout or line endings."""
    content = {
        "cases": [c.model_dump(mode="json") for c in sorted(cases, key=lambda c: c.id)],
        "keys": [k.model_dump(mode="json") for k in sorted(keys, key=lambda k: k.case_id)],
    }
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def key_problems(cases: Sequence[Case], keys: Sequence[CaseKey]) -> list[str]:
    """Problems that would make grading wrong or impossible. Empty means safe to grade."""
    problems = [
        f"{case_id}: more than one {what}"
        for what, ids in (("case", [c.id for c in cases]), ("key", [k.case_id for k in keys]))
        for case_id, count in Counter(ids).items()
        if count > 1
    ]
    by_id = {case.id: case for case in cases}
    problems += [f"{case_id}: no key" for case_id in by_id.keys() - {k.case_id for k in keys}]
    for key in keys:
        case = by_id.get(key.case_id)
        found = _key_problems(case, key) if case else ["no such case"]
        problems += [f"{key.case_id}: {problem}" for problem in found]
    return sorted(problems)


def _key_problems(case: Case, key: CaseKey) -> list[str]:
    problems = []
    answerable = isinstance(key.expected, Answered)
    if answerable == (case.category is Category.UNANSWERABLE):
        problems.append("the category and the expected status disagree")
    if isinstance(key.expected, Answered):
        if _has_float(key.expected.value):
            problems.append("write expected decimals and amounts as quoted strings")
        try:
            normalise(key.expected, case.answer_format)
        except FormatError as error:
            problems.append(f"the expected answer does not fit the format: {error}")
        if not key.sql:
            problems.append("an answerable case needs SQL")
        if not key.reference_requests:
            problems.append("an answerable case needs a verified REST route")
    problems += [
        f"reference path is out of scope: {request.path}"
        for request in key.reference_requests
        if not request.path.startswith(ALLOWED_PREFIXES)
    ]
    if key.tolerance is not None:
        problems += _tolerance_problems(case, key.tolerance)
    return problems


def _tolerance_problems(case: Case, tolerance: str) -> list[str]:
    try:
        value = Decimal(tolerance)
    except InvalidOperation:
        return ["the tolerance is not a decimal"]
    if not value.is_finite() or value <= 0:
        return ["the tolerance must be a positive number"]
    spec = case.answer_format
    if isinstance(spec, ListSpec):
        if not spec.ordered:
            return ["an unordered list cannot have a tolerance; state a rounding rule instead"]
        kinds = {f.kind for f in spec.fields} if spec.fields else {spec.kind}
    else:
        kinds = {spec.kind}
    if not kinds & {AnswerKind.DECIMAL, AnswerKind.MONEY}:
        return ["a tolerance only applies to decimals and money"]
    return []


def _has_float(value: JsonValue) -> bool:
    if isinstance(value, list):
        return any(_has_float(item) for item in value)
    if isinstance(value, dict):
        return any(_has_float(item) for item in value.values())
    return isinstance(value, float)
