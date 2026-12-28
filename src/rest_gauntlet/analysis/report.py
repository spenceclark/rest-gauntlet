"""Writes the report as Markdown, and the same counts as CSV files."""

import csv
import io
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from rest_gauntlet.contracts import Category, LimitName, Limits
from rest_gauntlet.effort import Bucket, EffortEntry
from rest_gauntlet.evaluation.grading import Verdict

from .data import Study
from .measures import (
    TOKEN_FIELDS,
    Cell,
    Comparison,
    Load,
    Spread,
    Total,
    build_cells,
    compare,
    spread,
)

type Row = Sequence[object]

_CATEGORY_NAMES = {
    Category.LOOKUP: "Lookup",
    Category.AMBIGUOUS: "Ambiguous terms",
    Category.RELATIONSHIPS: "Relationships",
    Category.PAGINATION: "Pagination",
    Category.AGGREGATION: "Aggregation",
    Category.MIXED: "Mixed",
    Category.UNANSWERABLE: "Cannot be answered",
}
_FAILURES = (
    Verdict.WRONG_ANSWER,
    Verdict.UNSUPPORTED_ANSWER,
    Verdict.FALSE_ABSTENTION,
    Verdict.WRONG_ABSTENTION,
    Verdict.FORMAT_FAILURE,
    Verdict.BUDGET_EXCEEDED,
    Verdict.MODEL_ERROR,
)


def write_report(
    study: Study, limits: Limits, out: Path, effort: Sequence[EffortEntry] = ()
) -> None:
    cells = build_cells(study)
    comparisons = compare(study, cells)
    files = {
        "report.md": markdown(study, cells, comparisons, limits, effort),
        "cells.csv": _csv(_cell_values(cell) for cell in cells),
        "questions.csv": _csv(_question_values(study, cells)),
        "comparisons.csv": _csv(_comparison_values(c) for c in comparisons),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")


def markdown(
    study: Study,
    cells: Sequence[Cell],
    comparisons: Sequence[Comparison],
    limits: Limits,
    effort: Sequence[EffortEntry] = (),
) -> str:
    sections = [
        "# REST Gauntlet results",
        _overview(study, cells, limits),
        _accuracy(cells),
        _endings(cells),
        _consistency(cells),
        _comparisons(comparisons),
        _categories(cells),
        _load(cells),
        _limits(cells, limits),
        _tokens(cells),
        _cost(study, cells),
        _models(study),
    ]
    if effort:
        sections.append(_effort(effort))
    return "\n\n".join(sections) + "\n"


def _overview(study: Study, cells: Sequence[Cell], limits: Limits) -> str:
    split = next(iter({study.cases[key.case_id].split for key in study.schedule}))
    questions = len({key.case_id for key in study.schedule})
    scheduled = len(study.schedule)
    lines = [
        f"{questions} {split} questions, {len(study.model_keys)} models and "
        f"{len(study.strategies)} strategies. {sum(c.scored for c in cells)} of {scheduled} "
        f"scheduled attempts are scored. Schedule seeds: {', '.join(map(str, study.seeds))}.",
        "",
        "## Gaps and warnings",
        "",
    ]
    notes = []
    if missing := sum(c.missing for c in cells):
        notes.append(f"Scheduled attempts with no record: {missing}.")
    if outages := sum(c.outages for c in cells):
        notes.append(f"Attempts that ended in an outage and were not replaced: {outages}.")
    if replaced := sum(c.replaced for c in cells):
        notes.append(f"Outages that were replaced: {replaced}. Their cost still counts.")
    if retries := sum(c.provider_retries for c in cells):
        notes.append(f"Model requests retried after a provider error: {retries}.")
    if retries := sum(c.transport_retries for c in cells):
        notes.append(
            f"Model requests retried after a lost connection: {retries}. What each failed request "
            "cost is unknown."
        )
    present = {(c.model, c.strategy) for c in cells}
    notes += [
        f"{model} with strategy {strategy} was never scheduled."
        for model in study.model_keys
        for strategy in study.strategies
        if (model, strategy) not in present
    ]
    for what, digests in (
        ("limits", {run.record.limits_sha256 for run in study.runs}),
        ("reduced specs", {run.record.spec_sha256 for run in study.runs}),
    ):
        if len(digests) > 1:
            notes.append(f"The runs used {len(digests)} different {what}.")
    if any(run.record.limits_sha256 != limits.digest() for run in study.runs):
        notes.append("Some runs used other limits than the ones shown in this report.")
    if unknown := sum(c.spend.of - c.spend.requests for c in cells):
        notes.append(
            f"Model requests of unknown cost: {unknown}. Spend that leaves some out is marked ≥."
        )
    return "\n".join(lines + ([f"- {note}" for note in notes] or ["None."]))


def _accuracy(cells: Sequence[Cell]) -> str:
    rows = [
        (
            *_names(c),
            c.scored,
            _share(c.passes, c.scored),
            _share(c.verdicts[Verdict.CORRECT_ANSWER], c.answerable),
            _share(c.verdicts[Verdict.CORRECT_ABSTENTION], c.unanswerable),
            _share(c.verdicts[Verdict.FALSE_ABSTENTION], c.answerable),
            _share(c.incorrect_assertions, c.scored),
            _share(c.verdicts[Verdict.BUDGET_EXCEEDED], c.scored),
        )
        for c in cells
    ]
    return _section(
        "Accuracy and abstention",
        "Outages and missing attempts are left out of every rate. All other failures count "
        "against the model. Answerable accuracy and false abstention are shares of attempts at "
        "answerable questions, and correct abstention of attempts at unanswerable ones. "
        "Incorrect assertions are wrong answers plus answers to unanswerable questions.",
        (
            "Model",
            "Strategy",
            "Scored",
            "Passed",
            "Answerable accuracy",
            "Correct abstention",
            "False abstention",
            "Incorrect assertions",
            "Budget failures",
        ),
        rows,
    )


def _endings(cells: Sequence[Cell]) -> str:
    return _section(
        "How attempts ended",
        "Every scheduled attempt is in exactly one column, apart from Replaced, which counts "
        "extra runs.",
        (
            "Model",
            "Strategy",
            "Passed",
            *(_words(verdict) for verdict in _FAILURES),
            "Outage",
            "Missing",
            "Replaced",
        ),
        [
            (
                *_names(c),
                c.passes,
                *(c.verdicts[verdict] for verdict in _FAILURES),
                c.outages,
                c.missing,
                c.replaced,
            )
            for c in cells
        ],
    )


def _consistency(cells: Sequence[Cell]) -> str:
    if max(q.scheduled for c in cells for q in c.questions) == 1:
        return "## Consistency\n\nEach question was tried once, so there is nothing to compare."
    rows = [
        (*_names(c), *(c.consistency[name] for name in ("all", "some", "none", "incomplete")))
        for c in cells
    ]
    return _section(
        "Consistency",
        "Questions by how many of their attempts passed. Inconsistent questions passed at least "
        "once and failed at least once. Questions with an outage or a missing attempt are counted "
        "as incomplete only.",
        ("Model", "Strategy", "Passed every time", "Inconsistent", "Never passed", "Incomplete"),
        rows,
    )


def _comparisons(comparisons: Sequence[Comparison]) -> str:
    pairs: dict[tuple[str, str, str], dict[bool, Comparison]] = defaultdict(dict)
    for c in comparisons:
        pairs[c.model, c.first, c.second][c.answerable_only] = c
    rows = [
        (
            model,
            f"{second} − {first}",  # noqa: RUF001
            _interval(both[False]),
            f"{both[False].better} / {both[False].worse}",
            both[False].questions,
            _interval(both[True]),
            both[True].questions,
        )
        for (model, first, second), both in pairs.items()
    ]
    return _section(
        "Differences between strategies",
        "Difference in pass rate in percentage points, with a 95% paired bootstrap interval over "
        "questions. Each question counts equally, and its repeats stay together. A positive number "
        "favours the strategy named first. Better and worse count questions.\n\n"
        "The intervals are not adjusted for the number of comparisons, so some will exclude zero "
        "by chance. They tend to be too narrow with few questions. No interval means that every "
        "question gave the same difference, so resampling cannot show how uncertain it is. That "
        "is not evidence that two strategies are equal. Unanswerable questions have no interval "
        "of their own because there are too few: use the counts above.",
        (
            "Model",
            "Pair",
            "All questions",
            "Better / worse",
            "Questions",
            "Answerable only",
            "Questions",
        ),
        rows,
    )


def _categories(cells: Sequence[Cell]) -> str:
    used = [category for category in Category if any(category in c.by_category for c in cells)]
    return _section(
        "Passes by category",
        "Passed attempts out of scored attempts.",
        ("Model", "Strategy", *(_CATEGORY_NAMES[category] for category in used)),
        [
            (*_names(c), *(_ratio(*c.by_category.get(category, (0, 0))) for category in used))
            for c in cells
        ],
    )


def _load(cells: Sequence[Cell]) -> str:
    return _section(
        "Latency and API load",
        "Median / p95 for each scored attempt, including failed ones. p95 is the nearest rank, "
        "so with fewer than 20 attempts it is the largest value. Tool calls include any that a "
        "limit stopped from running, so they can pass the limit. "
        "Target requests are those sent to InvenTree. The last three columns are totals. "
        "Denied requests were never sent, and unanswered ones timed out, lost their connection or "
        "were cancelled. Payload is measured before the response cap, and "
        "leaves out responses that never arrived.",
        (
            "Model",
            "Strategy",
            "Seconds",
            "Model requests",
            "Tool calls",
            "Target requests",
            "Payload KB",
            "Denied",
            "Unanswered",
            "Truncated",
        ),
        [
            (
                *_names(c),
                _spread(_spread_of(c.loads, "run_seconds"), 1),
                _spread(_spread_of(c.loads, "model_requests")),
                _spread(_spread_of(c.loads, "tool_calls")),
                _spread(_spread_of(c.loads, "target_requests")),
                _spread(spread(load.payload_bytes / 1000 for load in c.loads), 1),
                c.denied,
                c.unanswered,
                c.truncated,
            )
            for c in cells
        ],
    )


def _limits(cells: Sequence[Cell], limits: Limits) -> str:
    rows = []
    for name in LimitName:
        by_cell = [(c, _spread_of(c.passed_loads, name)) for c in cells]
        known = [(found.p95, c) for c, found in by_cell if found]
        highest = max((p95 for p95, _ in known), default=None)
        where = ", ".join(f"{c.model} {c.strategy}" for p95, c in known if p95 == highest)
        hits = [
            f"{c.model} {c.strategy}: {c.limit_hits[name]}" for c in cells if c.limit_hits[name]
        ]
        rows.append(
            (
                _words(name),
                f"{getattr(limits, name):g}",
                f"{highest:.4g} ({where})" if highest is not None else "–",  # noqa: RUF001
                sum(c.limit_hits[name] for c in cells),
                ", ".join(hits) or "–",  # noqa: RUF001
            )
        )
    return _section(
        "Limits",
        "Headroom of runs that passed, and every run that a limit ended.",
        ("Limit", "Value", "Highest p95 of passed runs", "Runs ended", "Where"),
        rows,
    )


def _tokens(cells: Sequence[Cell]) -> str:
    return _section(
        "Tokens",
        "Totals over every run, including replaced outages. Input columns do not overlap. "
        "Reasoning is part of output. ≥ marks a total that leaves out requests whose count the "
        "provider did not report.",
        ("Model", "Strategy", "Requests", *(_token_name(name) for name in TOKEN_FIELDS)),
        [
            (
                *_names(c),
                c.spend.of,
                *(_at_least(c.tokens[name], f"{c.tokens[name].known:,}") for name in TOKEN_FIELDS),
            )
            for c in cells
        ],
    )


def _cost(study: Study, cells: Sequence[Cell]) -> str:
    table = _section(
        "Cost in USD",
        "Totals over every run, including replaced outages. Only the provider-reported column is "
        "a charge the provider stated. The estimate uses measured tokens at the dated rates "
        "below, and is not an invoice. The uncached equivalent prices the same requests with all "
        "input at the regular rate.\n\n"
        "Spend uses the provider's figure for each request where there is one, and the estimate "
        "otherwise. Cost per correct answer divides all spend by passes. ≥ marks a total that "
        "leaves out requests of unknown cost.",
        (
            "Model",
            "Strategy",
            "Provider-reported",
            "Estimated",
            "Uncached equivalent",
            "Spend",
            "Of which outages",
            "Per correct answer",
        ),
        [
            (
                *_names(c),
                _usd(c.provider_cost),
                _usd(c.estimated_cost),
                _usd(c.uncached_equivalent),
                _usd(c.spend),
                _usd(c.outage_spend),
                "undefined"
                if c.cost_per_correct is None
                else _usd(Total(c.cost_per_correct, c.spend.requests, c.spend.of)),
            )
            for c in cells
        ],
    )
    known = sum((c.spend.known for c in cells), Decimal(0))
    lines = [f"Total spend of recorded runs: ${known:.2f}."]
    if study.journal:
        journal = sum(study.journal.values(), Decimal(0))
        lines.append(
            f"The spend journal holds ${journal:.2f}, which counts requests of unknown cost at "
            f"their highest possible cost. ${study.interrupted_spend:.2f} of it is from runs that "
            "were cut off with the process and have no record, so no row above includes it."
        )
    return f"{table}\n\n{' '.join(lines)}"


def _models(study: Study) -> str:
    returned: dict[str, Counter[str]] = defaultdict(Counter)
    for run in study.runs:
        for usage in run.record.usage:
            if usage.request_id:
                name = (
                    f"{usage.model_id} via {usage.upstream}" if usage.upstream else usage.model_id
                )
                returned[run.record.key.model][name] += 1
    rows = []
    for key in study.model_keys:
        model, price = study.models[key], study.prices[key]
        rates = price.rates
        rows.append(
            (
                key,
                f"{model.model_id} via {model.upstream or model.route}",
                ", ".join(f"{name} ({n})" for name, n in sorted(returned[key].items())) or "none",
                f"{rates.input} / {rates.cache_read} / {rates.output}",
                price.checked,
                price.source,
            )
        )
    return _section(
        "Models and rates",
        "More than one returned model means the provider changed something during the runs. Rates "
        "are USD per million tokens for regular input, cache reads and output. The price file has "
        "the cache write and long-context rates.",
        ("Model", "Requested", "Returned (requests)", "Rates", "Checked", "Source"),
        rows,
    )


def _effort(entries: Sequence[EffortEntry]) -> str:
    rows = []
    for bucket in Bucket:
        if group := [entry for entry in entries if entry.bucket is bucket]:
            rows.append(
                (
                    bucket,
                    sum(e.hands_on_minutes for e in group),
                    sum(e.agent_minutes for e in group),
                    sum(e.changed_lines for e in group),
                    sum(e.manual_corrections for e in group),
                )
            )
    return _section(
        "Engineering effort",
        "Approximate. Shared is the harness, and domain is the work on facts. Changed lines leave "
        "out generated files, and do not show how much labour the work took.",
        ("Work", "Hands-on minutes", "Agent minutes", "Changed lines", "Manual corrections"),
        rows,
    )


def _section(title: str, text: str, header: Row, rows: Iterable[Row]) -> str:
    def line(values: Row) -> str:
        return f"| {' | '.join(str(value).replace('|', '\\|') for value in values)} |"

    table = [line(header), f"|{'---|' * len(header)}", *(line(row) for row in rows)]
    return f"## {title}\n\n{text}\n\n" + "\n".join(table)


def _names(cell: Cell) -> tuple[str, str]:
    return cell.model, cell.strategy.value


def _words(name: str) -> str:
    return name.replace("_", " ").capitalize()


def _token_name(field: str) -> str:
    return _words(field.removesuffix("_tokens"))


def _ratio(part: int, whole: int) -> str:
    return f"{part}/{whole}" if whole else "–"  # noqa: RUF001


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.1%})" if whole else "–"  # noqa: RUF001


def _points(value: Fraction) -> str:
    return f"{float(value * 100):+.1f}"


def _interval(comparison: Comparison) -> str:
    found = comparison.interval
    if found is None:
        return "too few questions"
    if found.low == found.high:
        return f"{_points(found.difference)} (no interval)"
    return f"{_points(found.difference)} ({_points(found.low)} to {_points(found.high)})"


def _spread_of(loads: Sequence[Load], name: str) -> Spread | None:
    return spread(getattr(load, name) for load in loads)


def _spread(found: Spread | None, digits: int = 0) -> str:
    if found is None:
        return "–"  # noqa: RUF001
    middle = f"{found.median:.{digits}f}" if digits else f"{found.median:g}"
    return f"{middle} / {found.p95:.{digits}f}"


def _at_least[T: (int, Decimal)](total: Total[T], text: str) -> str:
    if not total.requests:
        return "not reported" if total.of else "–"  # noqa: RUF001
    return text if total.complete else f"≥ {text}"


def _usd(total: Total[Decimal]) -> str:
    """At least three significant figures, since one cheap run can cost far below a cent."""
    places = max(4, 2 - total.known.adjusted()) if total.known else 4
    return _at_least(total, f"{total.known:.{places}f}")


def _cell_values(cell: Cell) -> dict[str, object]:
    row: dict[str, object] = {
        "model": cell.model,
        "strategy": cell.strategy.value,
        "scheduled": cell.scheduled,
        "missing": cell.missing,
        "replaced_outages": cell.replaced,
        "scored": cell.scored,
        "answerable": cell.answerable,
        "unanswerable": cell.unanswerable,
        "passes": cell.passes,
        "incorrect_assertions": cell.incorrect_assertions,
        **{verdict.value: cell.verdicts[verdict] for verdict in Verdict},
        **{
            f"questions_passed_{name}" if name != "incomplete" else "questions_incomplete": (
                cell.consistency[name]
            )
            for name in ("all", "some", "none", "incomplete")
        },
        **{f"hit_{name}": cell.limit_hits[name] for name in LimitName},
        "denied_requests": cell.denied,
        "unanswered_requests": cell.unanswered,
        "truncated_responses": cell.truncated,
        "provider_retries": cell.provider_retries,
        "transport_retries": cell.transport_retries,
    }
    for name in Load.__dataclass_fields__:
        found = _spread_of(cell.loads, name)
        row[f"{name}_median"] = found.median if found else None
        row[f"{name}_p95"] = found.p95 if found else None
    totals: Mapping[str, Total[int] | Total[Decimal]] = {
        **cell.tokens,
        "provider_cost_usd": cell.provider_cost,
        "estimated_cost_usd": cell.estimated_cost,
        "uncached_equivalent_usd": cell.uncached_equivalent,
        "spend_usd": cell.spend,
        "outage_spend_usd": cell.outage_spend,
    }
    row["billable_model_requests"] = cell.spend.of
    for name, total in totals.items():
        row[name] = total.known if total.requests else None
        row[f"{name}_known_requests"] = total.requests
    row["cost_per_correct_usd"] = cell.cost_per_correct if cell.spend.requests else None
    return row


def _question_values(study: Study, cells: Sequence[Cell]) -> Iterable[dict[str, object]]:
    for cell in cells:
        for q in cell.questions:
            yield {
                "case_id": q.case_id,
                "category": study.cases[q.case_id].category.value,
                "model": cell.model,
                "strategy": cell.strategy.value,
                "passes": q.passes,
                "scored": q.scored,
                "scheduled": q.scheduled,
            }


def _comparison_values(c: Comparison) -> dict[str, object]:
    found = c.interval
    return {
        "model": c.model,
        "first": c.first.value,
        "second": c.second.value,
        "questions": "answerable" if c.answerable_only else "all",
        "compared": c.questions,
        "dropped": c.dropped,
        "second_better": c.better,
        "second_worse": c.worse,
        "difference": float(found.difference) if found else None,
        "low_95": float(found.low) if found else None,
        "high_95": float(found.high) if found else None,
    }


def _csv(rows: Iterable[Mapping[str, object]]) -> str:
    """Unknown values are empty, never 0."""
    listed = list(rows)
    text = io.StringIO()
    if listed:
        writer = csv.DictWriter(text, list(listed[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(listed)
    return text.getvalue()
