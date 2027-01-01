"""What the private traces show about each profile: which changes a run met, and any faults.

Diagnostic only. Nothing here affects a grade.
"""

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import parse_qsl

from rest_gauntlet.contracts import RunRecord, StrategyId

from ..profiles import Profile
from .data import GradedStudy


@dataclass(frozen=True)
class Exposure:
    profile: Profile
    requests: int
    refused: int
    """The public contract answered with a 4xx, and sent nothing on."""
    errors: int
    """Other 4xx and 5xx answers."""
    faults: int
    """Mistakes in the facade. A scored run must have none."""
    dropped: int
    """Runs with a tool argument that never reached the API, such as a filter name that the tool
    does not have. The model then gets an unfiltered list, and no error."""
    runs: int
    """Runs with generated tools, which `dropped` is out of."""
    questions: Mapping[str, int]
    """For each interface mapping, how many questions met it at least once."""


def exposures(study: GradedStudy) -> list[Exposure]:
    found = []
    for profile, cell in study.cells.items():
        counts: Counter[str] = Counter()
        met: dict[str, set[str]] = defaultdict(set)
        traces = study.traces.get(profile, ())
        for trace in traces:
            status, upstream = trace.get("status_code"), trace.get("upstream_path")
            if trace.get("fault"):
                counts["faults"] += 1
            elif isinstance(status, int) and status >= 400:
                counts["errors" if upstream else "refused"] += 1
            key, applied = trace.get("key"), trace.get("applied")
            if isinstance(key, dict) and isinstance(applied, list):
                for name in applied:
                    met[str(name)].add(str(key.get("case_id")))
        runs = [r.record for r in cell.runs if r.scored and r.record.key.strategy is StrategyId.E]
        found.append(
            Exposure(
                profile=profile,
                requests=len(traces),
                refused=counts["refused"],
                errors=counts["errors"],
                faults=counts["faults"],
                dropped=sum(bool(dropped_arguments(run)) for run in runs),
                runs=len(runs),
                questions={name: len(met[name]) for name in sorted(met)},
            )
        )
    return found


def dropped_arguments(record: RunRecord) -> set[str]:
    """Names of arguments that no request of the run had in its query, or as part of its path."""
    sent = {name for e in record.gateway_events for name, _ in parse_qsl(e.query, True)}
    parts = {part for event in record.gateway_events for part in event.path.split("/")}
    missing = set()
    for call in record.tool_calls:
        if call.failed:
            continue
        for name, value in _arguments(call.arguments).items():
            if value is not None and name not in sent and str(value) not in parts:
                missing.add(name)
    return missing


def _arguments(text: str) -> Mapping[str, object]:
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def unmet(study: GradedStudy) -> Mapping[str, Sequence[str]]:
    """For each question, the mappings it should meet that no run of it did. A name that no trace
    has at all may be a record change, which traces cannot show, so it is listed too."""
    met: dict[str, set[str]] = defaultdict(set)
    for traces in study.traces.values():
        for trace in traces:
            key, applied = trace.get("key"), trace.get("applied")
            if isinstance(key, dict) and isinstance(applied, list):
                met[str(key.get("case_id"))] |= set(map(str, applied))
    return {
        p.case.id: missing
        for p in study.questions.paired
        if (missing := [name for name in p.exposures if name not in met[p.case.id]])
    }
