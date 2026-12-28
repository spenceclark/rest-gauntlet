"""Use of the endpoints that were added to be ignored. Exploratory, see docs/analysis-plan.md."""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from statistics import fmean

import yaml

from rest_gauntlet.contracts import CaseKey, Operation, RunRecord, StrategyId, in_scope
from rest_gauntlet.spec import load_reduced_spec

from .data import Run, Study
from .measures import spend, total_cost

LOOKUP_STRATEGIES = (StrategyId.B, StrategyId.C, StrategyId.D)
"""Only these open one definition at a time, so only they show what was looked at."""


class Kind(StrEnum):
    RELEVANT = "relevant"
    LOOKALIKE = "lookalike"
    UNRELATED = "unrelated"


DISTRACTORS = (Kind.LOOKALIKE, Kind.UNRELATED)


@dataclass(frozen=True)
class Catalogue:
    """The kind of every operation, found by its ID or by a request's path.

    A question that needs a distractor makes it relevant, for that question only. So does every
    operation on the same resource, since a list and its records often give the same answer.
    """

    kinds: Mapping[str, Kind]
    operations: tuple[Operation, ...]
    sha256: str
    """Of the label file, as a schedule stores it."""
    needed: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """The resources of the distractors that each question needs, by case ID."""

    @classmethod
    def load(cls, path: Path, needed: Path | None = None) -> Catalogue:
        """`needed` is a file from `evaluation needed`.

        Raises ValueError unless every operation of the reduced spec has exactly one label.
        """
        labels = yaml.safe_load(path.read_text(encoding="utf-8"))
        listed = [(name, Kind(kind)) for kind, names in labels.items() for name in names]
        operations = load_reduced_spec().operations
        if sorted(name for name, _ in listed) != sorted(op.operation_id for op in operations):
            raise ValueError(f"{path} must label each operation of the reduced spec once")
        catalogue = cls(dict(listed), operations, hashlib.sha256(path.read_bytes()).hexdigest())
        if needed is None:
            return catalogue
        paths = {op.operation_id: op.path for op in operations}
        found = {}
        for case_id, names in json.loads(needed.read_text(encoding="utf-8")).items():
            if wrong := [n for n in names if catalogue.kinds.get(n) not in DISTRACTORS]:
                raise ValueError(f"{needed}: {case_id} lists {wrong[0]}, which is no distractor")
            found[case_id] = frozenset(_resource(paths[name]) for name in names)
        return replace(catalogue, needed=found)

    def kind_of(self, path: str, case_id: str = "") -> Kind | None:
        """None for a path that is no operation's."""
        operation = self.operation_at(path)
        return self._kind(operation, case_id) if operation else None

    def kind_of_operation(self, operation_id: str, case_id: str) -> Kind | None:
        found = [op for op in self.operations if op.operation_id == operation_id]
        return self._kind(found[0], case_id) if found else None

    def _kind(self, operation: Operation, case_id: str) -> Kind:
        if _resource(operation.path) in self.needed.get(case_id, ()):
            return Kind.RELEVANT
        return self.kinds[operation.operation_id]

    def operation_at(self, path: str) -> Operation | None:
        # A path refused for carrying its query still shows which endpoint was meant.
        path = path.partition("?")[0]
        if not in_scope(path):
            return None
        parts = path.strip("/").split("/")
        # `/custom/` also fits `/{statusmodel}/`, so the template with fewest placeholders wins.
        fits = [op for op in self.operations if _fits(op.path.strip("/").split("/"), parts)]
        return min(fits, key=lambda op: op.path.count("{"))


def needed_distractors(keys: Iterable[CaseKey], catalogue: Catalogue) -> dict[str, list[str]]:
    """The distractors on each question's reference route. Questions without any are left out."""
    found = {}
    for key in keys:
        used = [catalogue.operation_at(request.path) for request in key.reference_requests]
        names = {
            op.operation_id for op in used if op and catalogue.kinds[op.operation_id] in DISTRACTORS
        }
        if names:
            found[key.case_id] = sorted(names)
    return found


def _resource(path: str) -> str:
    return path.partition("{")[0]


def _fits(template: Sequence[str], parts: Sequence[str]) -> bool:
    return len(template) == len(parts) and all(
        a == b or a.startswith("{") for a, b in zip(template, parts, strict=True)
    )


@dataclass(frozen=True)
class DistractorUse:
    """One model and strategy, over scored runs. A refused request counts like any other."""

    model: str
    strategy: StrategyId
    runs: int
    tried: Counter[Kind]
    """Runs that requested at least one endpoint of each kind."""
    tried_any: int
    requests: Counter[Kind | None]
    """Requests by kind. None is a path that is no operation's."""
    opened: int | None
    """Runs that opened a distractor's definition. None where that cannot be seen."""

    @property
    def distractor_requests(self) -> int:
        return sum(self.requests[kind] for kind in DISTRACTORS)


@dataclass(frozen=True)
class Group:
    """Runs of one strategy that did, or did not, try a distractor."""

    strategy: StrategyId
    tried: bool
    runs: int
    passes: int
    mean_cost: float | None
    mean_seconds: float


def distractor_use(study: Study, catalogue: Catalogue) -> tuple[list[DistractorUse], list[Group]]:
    """Raises ValueError if the labels changed after the runs."""
    if study.labels - {catalogue.sha256}:
        raise ValueError("the operation labels are not the ones fixed before these runs")
    cells: dict[tuple[str, StrategyId], list[Run]] = defaultdict(list)
    groups: dict[tuple[StrategyId, bool], list[Run]] = defaultdict(list)
    for run in study.runs:
        if run.scored:
            key = run.record.key
            cells[key.model, key.strategy].append(run)
            tried = bool(_requested(run.record, catalogue).keys() & set(DISTRACTORS))
            groups[key.strategy, tried].append(run)
    uses = [
        _use(model, strategy, cells[model, strategy], catalogue)
        for model in study.model_keys
        for strategy in study.strategies
        if (model, strategy) in cells
    ]
    return uses, [_group(study, *key, groups[key]) for key in sorted(groups)]


def _requested(record: RunRecord, catalogue: Catalogue) -> Counter[Kind | None]:
    case_id = record.key.case_id
    return Counter(catalogue.kind_of(event.path, case_id) for event in record.gateway_events)


def _use(
    model: str, strategy: StrategyId, runs: Collection[Run], catalogue: Catalogue
) -> DistractorUse:
    each = [_requested(run.record, catalogue) for run in runs]
    opened = [_opened(run.record, catalogue) for run in runs]
    return DistractorUse(
        model=model,
        strategy=strategy,
        runs=len(runs),
        tried=Counter(kind for kinds in each for kind in kinds if kind),
        tried_any=sum(any(kinds[kind] for kind in DISTRACTORS) for kinds in each),
        requests=sum(each, Counter()),
        opened=sum(opened) if strategy in LOOKUP_STRATEGIES else None,
    )


def _opened(record: RunRecord, catalogue: Catalogue) -> bool:
    return any(
        catalogue.kind_of_operation(_operation_id(call.arguments), record.key.case_id)
        in DISTRACTORS
        for call in record.tool_calls
        if call.name == "get_operation"
    )


def _operation_id(arguments: str) -> str:
    """Models sometimes send arguments that are not a JSON object."""
    try:
        found = json.loads(arguments)
    except ValueError:
        return ""
    return str(found.get("operation_id", "")) if isinstance(found, dict) else ""


def _group(study: Study, strategy: StrategyId, tried: bool, runs: Sequence[Run]) -> Group:
    costs = [
        total_cost(run.record.usage, study.prices[run.record.key.model], spend) for run in runs
    ]
    known = [float(cost.known) for cost in costs if cost.complete]
    return Group(
        strategy=strategy,
        tried=tried,
        runs=len(runs),
        passes=sum(run.grade.passed for run in runs),
        mean_cost=fmean(known) if known else None,
        mean_seconds=fmean(
            (run.record.finished_at - run.record.started_at).total_seconds() for run in runs
        ),
    )
