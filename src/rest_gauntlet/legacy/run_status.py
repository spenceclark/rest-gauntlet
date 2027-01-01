"""Shows how a study is going, and which changes each question really met. Only reads."""

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path

from rest_gauntlet.contracts import GatewayOutcome, ReducedSpec, RunOutcome, RunRecord, StrategyId

from .fixture import HOME
from .profiles import ApiContract, Profile
from .run_cases import Question
from .run_execute import (
    MAX_REPLACEMENTS,
    STARTS,
    RunTraces,
    latest,
    load_manifest,
    read_cell,
    read_traces,
)
from .run_freeze import model_versions
from .run_ledger import spend_by_study, whole_lines
from .study import StudyName, study_directory


def study_status(study: StudyName, home: Path = HOME) -> str:
    """Names no question, so it is safe to read during a sealed run."""
    manifest = load_manifest(study, home)
    spent = spend_by_study(home)
    planned = Counter((key.profile, key.run.model) for key in manifest.schedule)
    lines = []
    done = outages = worst = lost = faults = 0
    errors: Counter[str] = Counter()
    for profile in Profile:
        records = read_cell(study, profile, home)
        current = latest(records)
        done += len(current)
        faults += sum(
            trace.fault is not None
            for run in read_traces(study, profile, home).values()
            for trace in run.traces
        )
        replaced = Counter(r.key for r in records if r.replaces is not None)
        for model in manifest.options.models:
            mine = [r for r in current.values() if r.key.model == model]
            endings = Counter(r.outcome for r in mine)
            text = ", ".join(f"{name} {n}" for name, n in sorted(endings.items())) or "nothing yet"
            lines.append(f"  {profile} {model}: {len(mine)} of {planned[profile, model]}. {text}")
        for key, record in current.items():
            if record.outcome is RunOutcome.INFRASTRUCTURE_ERROR:
                outages += 1
                worst = max(worst, replaced[key])
                lost += replaced[key] >= MAX_REPLACEMENTS
                errors[f"{key.model}: {str(record.error)[:160]}"] += 1
    here = spent.get(study, Decimal(0))
    head = [
        f"{done} of {len(manifest.schedule)} runs recorded, ${here:.2f} spent here and "
        f"${sum(spent.values(), Decimal(0)):.2f} by all of Part 2"
    ]
    if done:
        head.append(
            f"at this rate the whole study costs ${here / done * len(manifest.schedule):.2f}"
        )
    lines.append(
        f"{outages} outages. The most replacements of one is {worst}, and {lost} are missing "
        f"after {MAX_REPLACEMENTS}"
    )
    lines += [f"  {n} x {error}" for error, n in errors.most_common(8)]
    lines.append(f"{faults} facade faults")
    for model, versions in model_versions([study], home).items():
        warning = " CHANGED DURING THE STUDY" if len(versions) > 1 else ""
        lines.append(f"  {model} ran as {' and '.join(versions)}{warning}")
    for event in whole_lines(study_directory(study, home) / STARTS)[-2:]:
        when = event.get("stopped_at") or event.get("started_at")
        lines.append(f"{event['event']} {when} {event.get('reason') or event.get('commit')}")
    return "\n".join([*head, *lines])


def exposure_report(
    study: StudyName,
    questions: Sequence[Question],
    specs: Mapping[ApiContract, ReducedSpec],
    home: Path = HOME,
) -> str:
    """Markdown. What the models met, from the traces, and not whether they were right.

    A change to the records leaves no mark in a trace, so an exposure that was "not seen" may be one
    of those. Check it by hand.
    """
    out = [
        f"# Exposure in {study}",
        "",
        "| Question | Profile | Runs | Mappings met | Expected, not seen | Requests | Refused by "
        "the contract | Denied | Shortened | Unknown arguments | Faults |",
        "|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for profile in Profile:
        by_case: defaultdict[str, list[RunRecord]] = defaultdict(list)
        for record in latest(read_cell(study, profile, home)).values():
            by_case[record.key.case_id].append(record)
        traces = read_traces(study, profile, home)
        for question in questions:
            records = by_case[question.case.id]
            out.append(_row(question, profile, records, traces, specs[profile.contract]))
    return "\n".join(out) + "\n"


def _row(
    question: Question,
    profile: Profile,
    records: list[RunRecord],
    traces: Mapping[str, RunTraces],
    spec: ReducedSpec,
) -> str:
    seen = [t for r in records if (run := traces.get(r.record_id)) for t in run.traces]
    events = [event for record in records for event in record.gateway_events]
    met = Counter(mapping for trace in seen for mapping in trace.applied)
    # The facade answered by itself, so nothing was sent on.
    refused = sum(t.upstream_path is None and t.status_code is not None for t in seen)
    cells = (
        question.case.id,
        profile,
        len(records),
        ", ".join(f"{name} x{n}" for name, n in sorted(met.items())) or "none",
        ", ".join(name for name in question.exposures if name not in met) or "none",
        len(seen),
        refused,
        sum(event.outcome is GatewayOutcome.DENIED for event in events),
        sum(event.truncated for event in events),
        unknown_arguments(records, spec),
        sum(trace.fault is not None for trace in seen),
    )
    return f"| {' | '.join(map(str, cells))} |"


def unknown_arguments(records: Iterable[RunRecord], spec: ReducedSpec) -> int:
    """Arguments of generated tools that the tool does not have.

    FastMCP drops them without an error, so the model gets an unfiltered list instead.
    """
    known = tool_parameters(spec)
    count = 0
    for record in records:
        if record.key.strategy is not StrategyId.E:
            continue
        for call in record.tool_calls:
            try:
                arguments = json.loads(call.arguments)
            except ValueError:
                continue
            if call.name in known and isinstance(arguments, dict):
                count += len(arguments.keys() - known[call.name])
    return count


def tool_parameters(spec: ReducedSpec) -> dict[str, set[str]]:
    """What each generated tool accepts, without building the tools."""
    return {
        # FastMCP ends a tool's name at a double underscore.
        operation.operation_id.partition("__")[0]: {
            parameter["name"]
            for parameter in spec.document["paths"][operation.path]["get"].get("parameters", [])
        }
        for operation in spec.operations
    }
