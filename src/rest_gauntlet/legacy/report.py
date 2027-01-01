"""`report`: every table and figure of a graded study, rebuilt from stored files only.

The rules are in docs/legacy-analysis-plan.md. It reads no answer key.
"""

import argparse
import csv
import hashlib
import io
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from rest_gauntlet.analysis.data import ModelTable, read_journal
from rest_gauntlet.analysis.measures import Load, spend, total_cost
from rest_gauntlet.benchmark.setup import ROOT
from rest_gauntlet.contracts import LimitName, Split, StrategyId
from rest_gauntlet.runner import PriceTable

from .analysis.chart import accuracy_chart
from .analysis.data import Ending, Freeze, GradedStudy, load_graded, read_freeze
from .analysis.estimates import (
    CLEAN,
    COMBINED,
    CORE,
    DIRTY,
    ENTERPRISE,
    LEGACY,
    SECONDARY,
    Condition,
    Contrast,
    Estimate,
    Measured,
    measure,
)
from .analysis.exposure import exposures, unmet
from .analysis.pairs import REPEATED, compare_models, flips, question_passes
from .analysis.questions import Question, load_questions
from .analysis.review import SHEET, read_causes, write_packet
from .analysis.usage import Usage, reconcile, usages
from .cases import Role, Stratum, Transition
from .fixture import HOME
from .profiles import Profile
from .run_cases import paired_digest
from .study import study_directory

MARGIN = 5
"""Points. A smaller change is not called meaningful."""
PLAN = ROOT / "docs/legacy-analysis-plan.md"
CHART = "accuracy.svg"
_NONE = "–"  # noqa: RUF001
_MINUS = "−"  # noqa: RUF001

type Row = Sequence[object]


def write_report(
    study: GradedStudy, out: Path, *, without: Sequence[str] = (), plan_matches: bool | None = None
) -> None:
    """`without` names disputed pairs, for one more set of estimates that leaves them out."""
    used = usages(study)
    files = {
        "report.md": markdown(study, used, without, plan_matches, _review(out)),
        CHART: _chart(study),
        "cells.csv": _csv(_cell_values(study, usage) for usage in used),
        "questions.csv": _csv(_question_values(study)),
        "estimates.csv": _csv(_estimate_values(study)),
        "attempts.csv": _csv(_attempt_values(study)),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")


def markdown(
    study: GradedStudy,
    used: Sequence[Usage],
    without: Sequence[str] = (),
    plan_matches: bool | None = None,
    review: str = "",
) -> str:
    sections = [
        f"# Part 2 results: {study.grading.study}",
        _status(study, plan_matches),
        _headline(study),
        _four_cells(study),
        _secondary(study),
        _sensitivity(study, without) if without else "",
        _parts(study),
        _flips(study),
        _endings(study),
        _arms(study),
        _two_models(study),
        _cost(used),
        _load(used),
        _spend(study),
        _traces(study),
        review,
        _models(study),
    ]
    return "\n\n".join(section for section in sections if section) + "\n"


def _sealed(study: GradedStudy) -> bool:
    return not study.questions.replay and study.questions.cases[0].split is Split.SCORED


def _status(study: GradedStudy, plan_matches: bool | None) -> str:
    grading, count = study.grading, len(study.questions.questions)
    if study.questions.replay:
        kind = (
            f"**A replay of {count} of Part 1's questions, as development material.** They are "
            "public, and their results are never added to those of the new questions or compared "
            "with Part 1's figures. Nothing here is confirmatory."
        )
    elif _sealed(study):
        kind = (
            f"{count} sealed questions. The change from Clean to Enterprise is the primary result. "
            "Everything else is exploratory."
        )
    else:
        kind = f"**{count} development questions, so nothing here is confirmatory.**"
    lines = [
        kind,
        f"Questions sha256 `{grading.questions_sha256}`. Questions and keys sha256 "
        f"`{grading.sealed_sha256}`, "
        + ("the same as the freeze." if grading.frozen else "not checked against a freeze."),
    ]
    if plan_matches is False:
        lines.append("**The analysis plan has changed since the freeze.** Say how and why.")
    if grading.unfinished:
        lines.append(
            f"**{grading.unfinished} scheduled attempts never ran.** They count as missing."
        )
    return "\n\n".join(lines)


def _whole(study: GradedStudy, models: Sequence[str] | None = None) -> Measured | None:
    return _part(study, lambda _: True, models)


def _part(
    study: GradedStudy, keep: Callable[[Question], bool], models: Sequence[str] | None = None
) -> Measured | None:
    questions = [q for q in study.questions.questions if keep(q)]
    if not questions:
        return None
    return measure(study.scores(), questions, (COMBINED, *SECONDARY), models or _core_models(study))


def _core_models(study: GradedStudy) -> list[str]:
    """Those scheduled with generated tools in all four profiles."""
    in_each = [
        {key.model for key in cell.schedule if key.strategy is StrategyId.E}
        for cell in study.cells.values()
    ]
    return [m for m in study.models if all(m in found for found in in_each)]


def _exposed(question: Question) -> bool:
    """The focal questions outside the routine stratum: 32 of the 80 sealed ones."""
    return question.role is Role.FOCAL and question.stratum != Stratum.ROUTINE


def verdict(estimate: Estimate) -> str:
    """The sentence that the plan allows for the primary result."""
    if estimate.interval is None:
        return "There are too few independent scenarios for an interval."
    low, high = (100 * limit for limit in estimate.interval)
    if high < 0:
        return "Accuracy fell."
    if low > 0:
        return "Accuracy rose."
    if low >= -MARGIN and high <= MARGIN:
        return f"No change of more than {MARGIN} points, either way."
    return "Not settled: the interval includes no change, and changes that would matter."


def _headline(study: GradedStudy) -> str:
    title = "## Clean to Enterprise"
    whole = _whole(study)
    if whole is None:
        return f"{title}\n\nNo scenario has a complete set of attempts, so there is no estimate."
    rows = [("All questions", whole)]
    if exposed := _part(study, _exposed):
        rows.append(("Focal questions outside the routine stratum", exposed))
    main = whole.find(COMBINED)
    lines = [
        title,
        f"**{_points(main.difference)} points** ({_interval(main)}), averaged over "
        f"{len(whole.models)} models. {verdict(main)}",
        _table(
            (
                "Questions",
                "Scenarios",
                "Clean",
                "Enterprise",
                "Change, points",
                "95% interval",
                "Leaving out one group",
                "If missing attempts all went badly / well",
            ),
            [
                (
                    name,
                    found.scenarios,
                    _rate(found, CLEAN),
                    _rate(found, ENTERPRISE),
                    _points(found.find(COMBINED).difference),
                    _interval(found.find(COMBINED)),
                    _range(found.find(COMBINED).without_one_group),
                    _range(found.find(COMBINED).bounds) if _missing(study) else "none missing",
                )
                for name, found in rows
            ],
        ),
        "Attempts are averaged within a question, then the two questions within a scenario, then "
        "models, then scenarios. The interval redraws whole scenario groups within each stratum "
        "10,000 times. It describes scenarios like these on this one fixture and these changes, "
        "and not enterprise systems in general.",
    ]
    if whole.incomplete_blocks:
        lines.append(
            f"{whole.incomplete_blocks} of {whole.blocks + whole.incomplete_blocks} blocks are "
            "left out, because one of their four attempts has no score."
        )
    if whole.left_out:
        lines.append(f"Scenarios left out whole: {', '.join(whole.left_out)}.")
    if whole.lone_strata and main.interval:
        lines.append(
            f"These strata have one group each, so the interval is too narrow: "
            f"{', '.join(whole.lone_strata)}."
        )
    return "\n\n".join(lines)


def _missing(study: GradedStudy) -> bool:
    core = set(CORE)
    return any(s is None for attempt, s in study.scores().items() if attempt.condition in core)


def _four_cells(study: GradedStudy) -> str:
    """Raw counts, and the averages that the estimates use."""
    scores = study.scores()
    rows = []
    for model in _core_models(study):
        found = _whole(study, [model])
        cells = []
        for condition in CORE:
            values = [s for a, s in scores.items() if (a.condition, a.model) == (condition, model)]
            known = [value for value in values if value is not None]
            average = _rate(found, condition) if found else _NONE
            cells.append(f"{average} ({sum(known)}/{len(known)})")
        rows.append((model, *cells))
    return _section(
        "Accuracy in the four profiles",
        f"![Pass rate in each profile, by model]({CHART})\n\nGenerated tools. Each rate is "
        "averaged as the estimates are. The counts beside it are attempts "
        "that passed, over attempts that have a score.",
        ("Model", *(c.profile.capitalize() for c in CORE)),
        rows,
    )


def _secondary(study: GradedStudy) -> str:
    models = _core_models(study)
    shown = [("Average of the models", _whole(study))]
    shown += [(model, _whole(study, [model])) for model in models]
    rows = [
        (
            contrast.name,
            *(_with_interval(found.find(contrast)) if found else _NONE for _, found in shown),
        )
        for contrast in (COMBINED, *SECONDARY)
    ]
    return _section(
        "Interface and records (exploratory)",
        "Points, with a 95% interval that is not adjusted for the number of comparisons. The "
        "interaction is how much more the interface costs on the modified records than on the "
        "original ones: below zero, the two changes together are worse than their sum.",
        ("Change", *(name for name, _ in shown)),
        rows,
    )


def _sensitivity(study: GradedStudy, without: Sequence[str]) -> str:
    known = {q.pair_id for q in study.questions.questions}
    if unknown := set(without) - known:
        raise ValueError(f"no such pair: {', '.join(sorted(unknown))}")
    found = _part(study, lambda q: q.pair_id not in without)
    return _section(
        "Without the disputed pairs",
        f"Left out whole: {', '.join(sorted(without))}.",
        ("Change", "Points"),
        [
            (c.name, _with_interval(found.find(c)) if found else _NONE)
            for c in (COMBINED, *SECONDARY)
        ],
    )


def _parts(study: GradedStudy) -> str:
    """Each part of the questions alone. The replay has only the kinds of key."""
    transitions = study.grading.transitions
    parts: list[tuple[str, Callable[[Question], bool]]] = []
    if not study.questions.replay:
        parts += [(f"{r.capitalize()} questions", lambda q, r=r: q.role is r) for r in Role]
        parts += [(f"Stratum: {s}", lambda q, s=s: q.stratum == s) for s in Stratum]
    names = {
        Transition.STABLE: "Same answer on both records",
        Transition.VALUE: "Another value on the modified records",
        Transition.STATUS: "Another status on the modified records",
    }
    parts += [(name, lambda q, t=t: transitions.get(q.case.id) is t) for t, name in names.items()]
    rows = []
    for name, keep in parts:
        if found := _part(study, keep):
            combined = found.find(COMBINED)
            rows.append(
                (
                    name,
                    found.scenarios,
                    found.questions,
                    *(_rate(found, c) for c in CORE),
                    _points(combined.difference),
                    _interval(combined),
                )
            )
    return _section(
        "Parts of the questions (exploratory)",
        "Averaged over the models. Small parts have wide intervals, and a few will leave out zero "
        "by chance.",
        (
            "Questions",
            "Scenarios",
            "Number",
            *(c.profile.capitalize() for c in CORE),
            "Clean to Enterprise",
            "95% interval",
        ),
        rows,
    )


def _flips(study: GradedStudy) -> str:
    scores = study.scores()
    steps = ((CLEAN, LEGACY), (CLEAN, DIRTY), (DIRTY, ENTERPRISE), (LEGACY, ENTERPRISE))
    rows = [
        (
            f"{before.profile.capitalize()} to {after.profile.capitalize()}",
            model,
            found.paired,
            found.lost,
            found.gained,
            found.kept,
            found.failed,
        )
        for before, after in (*steps, (CLEAN, ENTERPRISE))
        for model in _core_models(study)
        for found in [flips(scores, before, after, model)]
    ]
    table = _section(
        "Flips in both directions",
        "Attempts paired by question, model and attempt number. Repeats of one question also "
        "differ by chance, so a few flips each way are expected without any change.",
        (
            "Step",
            "Model",
            "Pairs",
            "Passed, then failed",
            "Failed, then passed",
            "Passed both",
            "Failed both",
        ),
        rows,
    )
    passes = question_passes(scores)
    changed = []
    for q in study.questions.questions:
        for model in _core_models(study):
            cells = [passes.get((q.case.id, model, c)) for c in CORE]
            if len({c and c.scored and Fraction(c.passed, c.scored) for c in cells}) > 1:
                transition = study.grading.transitions[q.case.id]
                where = (q.case.id, q.stratum, q.role or _NONE, transition)
                changed.append((*where, model, *(c or _NONE for c in cells)))
    if not changed:
        return f"{table}\n\nNo question's pass rate differed between profiles."
    listed = _table(
        ("Question", "Stratum", "Role", "Key", "Model", *(c.profile.capitalize() for c in CORE)),
        changed,
    )
    return (
        f"{table}\n\nQuestions whose pass rate differed between profiles. Key says what the "
        f"changed records do to the right answer.\n\n{listed}"
    )


def _endings(study: GradedStudy) -> str:
    counts: dict[tuple[Condition, str], Counter[Ending]] = {}
    for attempt, run in study.current().items():
        counts.setdefault((attempt.condition, attempt.model), Counter())[study.ending(run)] += 1
    rows = [
        (*_where(condition), model, *(counts[condition, model][ending] for ending in Ending))
        for condition in study.conditions
        for model in study.models
        if (condition, model) in counts
    ]
    return _section(
        "How attempts ended",
        "A wrong definite answer is a value that is wrong, or any value where the question could "
        "not be answered as asked. An unnecessary abstention is one where it could. Execution "
        "failures are a bad format, an exhausted limit or a model error. A definite answer says "
        "nothing about how confident the model was.",
        ("Profile", "Strategy", "Model", *(ending.capitalize() for ending in Ending)),
        rows,
    )


def _arms(study: GradedStudy) -> str:
    """Domain guidance on Enterprise, if B, C or D ran there."""
    here = [c for c in study.conditions if c.profile is Profile.ENTERPRISE]
    if len(here) < 2:
        return ""
    scheduled = {
        c: {k.model for k in study.cells[c.profile].schedule if k.strategy is c.strategy}
        for c in here
    }
    models = [m for m in study.models if all(m in found for found in scheduled.values())]
    b, c, d = (Condition(Profile.ENTERPRISE, s) for s in (StrategyId.B, StrategyId.C, StrategyId.D))
    contrasts = [
        Contrast(name, {one: 1, other: -1})
        for name, one, other in (
            (f"Skill (C {_MINUS} B)", c, b),
            (f"Annotations (D {_MINUS} B)", d, b),
            (f"Generated tools (E {_MINUS} B)", ENTERPRISE, b),
        )
        if one in here and other in here
    ]
    questions = study.questions.questions
    found = measure(study.scores(), questions, contrasts, models, here) if models else None
    title = "## Domain guidance on Enterprise (exploratory)"
    if found is None:
        return f"{title}\n\nNo model has a complete set of attempts in every strategy."
    rates = _table(("Strategy", "Pass rate"), [(x.strategy, _rate(found, x)) for x in here])
    return (
        f"{title}\n\n{', '.join(models)} only. C and D differ from B only in the guidance, but E "
        f"differs in how it reaches the API too, so E against B is not an effect of guidance.\n\n"
        f"{rates}\n\n"
        + _table(
            ("Comparison", "Points, with 95% interval"),
            [(e.contrast.name, _with_interval(e)) for e in found.estimates],
        )
    )


def _two_models(study: GradedStudy) -> str:
    """What Part 3 needs to know about sending questions to the stronger model."""
    models = _core_models(study)
    if len(models) != 2:
        return ""
    found = compare_models(study.scores(), study.questions.questions, ENTERPRISE, models)
    total = found.paired
    if not total:
        return ""
    first, second = found.first, found.second

    def of_scenarios(names: tuple[str, ...] | None) -> str:
        return _share(len(names), found.scenarios) if names is not None else "needs more attempts"

    return _section(
        "One model against the other on Enterprise (exploratory)",
        "Generated tools, with attempts paired by question and number. The ceiling is hindsight: "
        "no router could know which model will succeed. A gain or loss is repeatable where one "
        f"model alone passed the same question at least {REPEATED} times.",
        ("Measure", "Result"),
        [
            ("Both correct", _share(found.both, total)),
            (f"Only {first} correct", _share(found.first_only, total)),
            (f"Only {second} correct", _share(found.second_only, total)),
            ("Neither correct", _share(found.neither, total)),
            (
                f"Net gain from always using {second}, points",
                _points(Fraction(found.second_only - found.first_only, total)),
            ),
            ("Ceiling, if either succeeds", _share(total - found.neither, total)),
            (f"Scenarios with a repeatable gain from {second}", of_scenarios(found.gains)),
            (f"Scenarios with a repeatable loss from {second}", of_scenarios(found.losses)),
        ],
    )


def _cost(used: Sequence[Usage]) -> str:
    return _section(
        "Cost of each policy",
        "USD over the attempts that have a score. “Per 1,000 questions” divides by those attempts, "
        "and “per correct answer” by the ones that passed. The provider's own figure is used where "
        "it gave one, and otherwise measured tokens at the dated prices below. Estimated says how "
        "many model requests that is. The uncached column prices every input token at the regular "
        "rate. ≥ marks a figure that leaves out requests of unknown cost.",
        (
            "Profile",
            "Strategy",
            "Model",
            "Attempts",
            "Per 1,000 questions",
            "Per correct answer",
            "Per 1,000, uncached",
            "Cached input",
            "Estimated",
        ),
        [
            (
                *_where(u.condition),
                u.model,
                u.cell.scored,
                _usd(u.per_thousand, u.spend.complete),
                _usd(u.per_correct, u.spend.complete),
                _usd(u.uncached_per_thousand, u.uncached.complete),
                f"{u.cache_share:.0%}" if u.cache_share is not None else _NONE,
                _ratio(u.estimated_requests, u.spend.of),
            )
            for u in used
        ],
    )


def _load(used: Sequence[Usage]) -> str:
    def mean(u: Usage, load: str, scale: float = 1) -> str:
        found = u.mean(load)
        return f"{found / scale:.1f}" if found is not None else _NONE

    return _section(
        "Time and load",
        "Over the attempts that have a score. Seconds leave out waiting for a provider that was "
        "busy. Requests and payload are means for one attempt, and payload is measured before the "
        "response cap. The last three columns are totals.",
        (
            "Profile",
            "Strategy",
            "Model",
            "Seconds, median / p95",
            "Model requests",
            "API requests",
            "Payload KB",
            "Shortened",
            "Denied",
            "Limits reached",
        ),
        [
            (
                *_where(u.condition),
                u.model,
                f"{u.seconds[0]:.1f} / {u.seconds[1]:.1f}" if u.seconds else _NONE,
                mean(u, "model_requests"),
                mean(u, "target_requests"),
                mean(u, "payload_bytes", 1000),
                u.cell.truncated,
                u.cell.denied,
                ", ".join(
                    f"{name}: {u.cell.limit_hits[name]}"
                    for name in LimitName
                    if u.cell.limit_hits[name]
                )
                or 0,
            )
            for u in used
        ],
    )


def _spend(study: GradedStudy) -> str:
    found = reconcile(study)
    rows: list[Row] = [
        ("Attempts that have a score", _usd(found.scored)),
        ("Outages, replaced or not", _usd(found.outages)),
    ]
    if study.journal:
        rows += [
            ("Runs cut off with their process, from the journal only", _usd(found.interrupted)),
            ("Held for requests of unknown cost, and rounding", _usd(found.unexplained)),
            ("**Spend journal for this study**", _usd(found.journal)),
        ]
    text = "What the research cost, which is more than using the policies above would."
    if not study.journal:
        text += " **There is no spend journal to check this against.**"
    elif found.unexplained < 0:
        text += " **The records cost more than the journal says, so one of them is wrong.**"
    if found.unknown_requests:
        text += f" {found.unknown_requests} model requests have an unknown cost."
    return _section("Research spend", text, ("Part", "USD"), rows)


def _traces(study: GradedStudy) -> str:
    title = "## What the private traces show"
    if not any(study.traces.values()):
        return f"{title}\n\nThere are no traces."
    found = exposures(study)
    faults = sum(e.faults for e in found)
    table = _table(
        (
            "Profile",
            "API requests",
            "Refused by the contract",
            "Other 4xx or 5xx",
            "Facade faults",
            "Runs with an argument that never reached the API",
        ),
        [
            (
                e.profile.capitalize(),
                e.requests,
                e.refused,
                e.errors,
                e.faults,
                _ratio(e.dropped, e.runs),
            )
            for e in found
        ],
    )
    names = sorted({name for e in found for name in e.questions})
    met = _table(
        ("Mapping", *(e.profile.capitalize() for e in found)),
        [(name, *(e.questions.get(name, 0) for e in found)) for name in names],
    )
    lines = [
        title,
        "**The facade failed, so these results must not be used until that is explained.**"
        if faults
        else "The facade never failed.",
        table,
        "The last column is for generated tools. A tool drops an argument that it does not have, "
        "such as an old filter name, and then returns an unfiltered list without an error.",
    ]
    if names:
        lines += ["Questions that met each interface mapping at least once:", met]
    if absent := unmet(study):
        lines += [
            "Expected exposures that no trace shows. Traces cannot show a changed record, so look "
            "for interface mappings here:",
            _table(("Question", "Not seen"), [(i, ", ".join(n)) for i, n in absent.items()]),
        ]
    return "\n\n".join(lines)


def _review(out: Path) -> str:
    if not (out / "review" / SHEET).exists():
        return ""
    causes, empty = read_causes(out / "review")
    return _section(
        "Reviewed runs",
        "A seeded sample, read with the model's identity hidden. Each cause is the first point "
        f"where the trace shows the run going wrong. {empty} runs are still to be read.",
        ("Sample", "Cause", "Runs"),
        [(sample, cause, count) for (sample, cause), count in sorted(causes.items())],
    )


def _models(study: GradedStudy) -> str:
    any_cell = next(iter(study.cells.values()))
    returned: dict[str, Counter[str]] = {m: Counter() for m in study.models}
    for cell in study.cells.values():
        for run in cell.runs:
            for usage in run.record.usage:
                if usage.request_id:
                    returned[run.record.key.model][usage.model_id] += 1
    rows = []
    for name in study.models:
        model, price = any_cell.models[name], any_cell.prices[name]
        rates = price.rates
        rows.append(
            (
                name,
                f"{model.model_id} via {model.upstream or model.route}",
                ", ".join(f"{k} ({n})" for k, n in sorted(returned[name].items())) or "none",
                f"{rates.input} / {rates.cache_read} / {rates.output}",
                price.checked,
            )
        )
    return _section(
        "Models and prices",
        "Prices are USD per million tokens of regular input, cached input and output. More than "
        "one returned model means that the provider changed something during the runs.",
        ("Model", "Requested", "Returned (requests)", "Prices", "Checked"),
        rows,
    )


def _chart(study: GradedStudy) -> str:
    rates = {}
    for model in _core_models(study):
        found = _whole(study, [model])
        rates[model] = [found.rates[c] if found else None for c in CORE]
    return accuracy_chart(
        "Pass rate in each profile",
        "Generated tools, averaged over scenarios",
        [c.profile.capitalize() for c in CORE],
        rates,
    )


def _cell_values(study: GradedStudy, u: Usage) -> dict[str, object]:
    cell = u.cell
    endings = Counter(
        study.ending(run)
        for attempt, run in study.current().items()
        if (attempt.condition, attempt.model) == (u.condition, u.model)
    )
    return {
        "profile": u.condition.profile.value,
        "strategy": u.condition.strategy.value,
        "model": u.model,
        "scheduled": cell.scheduled,
        "missing": cell.missing,
        "replaced_outages": cell.replaced,
        "scored": cell.scored,
        "passes": cell.passes,
        **{ending.replace(" ", "_"): endings[ending] for ending in Ending},
        "spend_usd": u.spend.known,
        "uncached_usd": u.uncached.known,
        "requests_of_unknown_cost": u.spend.of - u.spend.requests,
        "estimated_requests": u.estimated_requests,
        "model_requests": u.spend.of,
        "cache_share": u.cache_share,
        "seconds_median": u.seconds[0] if u.seconds else None,
        "seconds_p95": u.seconds[1] if u.seconds else None,
        "api_requests_mean": u.mean("target_requests"),
        "payload_bytes_mean": u.mean("payload_bytes"),
        "shortened_responses": cell.truncated,
        "denied_requests": cell.denied,
        **{f"hit_{name}": cell.limit_hits[name] for name in LimitName},
    }


def _place(study: GradedStudy, q: Question) -> dict[str, object]:
    return {
        "question": q.case.id,
        "pair": q.pair_id,
        "group": q.group_id,
        "stratum": q.stratum,
        "role": q.role.value if q.role else None,
        "transition": study.grading.transitions[q.case.id].value,
    }


def _question_values(study: GradedStudy) -> Iterable[dict[str, object]]:
    passes, questions = question_passes(study.scores()), study.questions.by_id
    for case_id, model, condition in sorted(passes):
        found = passes[case_id, model, condition]
        yield {
            **_place(study, questions[case_id]),
            "profile": condition.profile.value,
            "strategy": condition.strategy.value,
            "model": model,
            "passes": found.passed,
            "scored": found.scored,
        }


def _estimate_values(study: GradedStudy) -> Iterable[dict[str, object]]:
    models = _core_models(study)
    sets: list[tuple[str, Callable[[Question], bool]]] = [("all", lambda _: True)]
    sets.append(("focal outside routine", _exposed))
    for name, keep in sets:
        for who, chosen in (("average", models), *((m, [m]) for m in models)):
            if (found := _part(study, keep, chosen)) is None:
                continue
            for e in found.estimates:
                low, high = e.interval or (None, None)
                yield {
                    "questions": name,
                    "models": who,
                    "change": e.contrast.name,
                    "scenarios": found.scenarios,
                    "difference": float(e.difference),
                    "low_95": low,
                    "high_95": high,
                    "lowest_without_a_group": _float(e.without_one_group, 0),
                    "highest_without_a_group": _float(e.without_one_group, 1),
                    "lowest_if_missing": _float(e.bounds, 0),
                    "highest_if_missing": _float(e.bounds, 1),
                }


def _float(pair: tuple[Fraction, Fraction] | None, side: int) -> float | None:
    return float(pair[side]) if pair else None


_MEASURED = (
    *("ending", "seconds", "usd", "model_requests", "api_requests", "payload_bytes"),
    *("shortened", "denied", "limit", "spec_sha256", "record_id"),
)


def _attempt_values(study: GradedStudy) -> Iterable[dict[str, object]]:
    """For rule discovery in Part 3. No question, answer, request or error text."""
    questions, current = study.questions.by_id, study.current()
    for attempt in sorted(study.scores()):
        profile, strategy = attempt.condition
        run = current.get(attempt)
        row: dict[str, object] = {
            **_place(study, questions[attempt.case_id]),
            "profile": profile.value,
            "strategy": strategy.value,
            "model": attempt.model,
            "attempt": attempt.number,
        }
        row |= dict.fromkeys(_MEASURED)
        if run:
            record, load = run.record, Load.of(run.record)
            cost = total_cost(record.usage, study.cells[profile].prices[attempt.model], spend)
            row |= {
                "ending": study.ending(run).value,
                "seconds": round(load.run_seconds, 3),
                "usd": cost.known if cost.complete else None,
                "model_requests": load.model_requests,
                "api_requests": load.target_requests,
                "payload_bytes": load.payload_bytes,
                "shortened": sum(e.truncated for e in record.gateway_events),
                "denied": len(record.gateway_events) - load.target_requests,
                "limit": record.exhausted_limit.value if record.exhausted_limit else None,
                "spec_sha256": record.spec_sha256,
                "record_id": record.record_id,
            }
        yield row


def _csv(rows: Iterable[Mapping[str, object]]) -> str:
    """Unknown values are empty, never 0."""
    listed = list(rows)
    text = io.StringIO()
    if listed:
        writer = csv.DictWriter(text, list(listed[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(listed)
    return text.getvalue()


def _section(title: str, text: str, header: Row, rows: Iterable[Row]) -> str:
    return f"## {title}\n\n{text}\n\n{_table(header, rows)}"


def _table(header: Row, rows: Iterable[Row]) -> str:
    def line(values: Row) -> str:
        return f"| {' | '.join(str(value).replace('|', '\\|') for value in values)} |"

    return "\n".join([line(header), f"|{'---|' * len(header)}", *(line(row) for row in rows)])


def _where(condition: Condition) -> tuple[str, str]:
    return condition.profile.capitalize(), condition.strategy.value


def _points(value: float | Fraction) -> str:
    text = f"{float(value) * 100:+.1f}"
    return "0.0" if text in ("+0.0", "-0.0") else text.replace("-", _MINUS)


def _range(pair: tuple[float | Fraction, float | Fraction] | None) -> str:
    return f"{_points(pair[0])} to {_points(pair[1])}" if pair else _NONE


def _interval(estimate: Estimate) -> str:
    return _range(estimate.interval) if estimate.interval else "no interval"


def _with_interval(estimate: Estimate) -> str:
    return f"{_points(estimate.difference)} ({_interval(estimate)})"


def _rate(found: Measured, condition: Condition) -> str:
    return f"{float(found.rates[condition]):.1%}"


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.1%})" if whole else _NONE


def _ratio(part: int, whole: int) -> str:
    return f"{part}/{whole}" if whole else _NONE


def _usd(amount: Decimal | None, complete: bool = True) -> str:
    """At least three significant figures, since one run can cost far below a cent."""
    if amount is None:
        return "undefined"
    places = max(2, 2 - amount.adjusted()) if amount else 2
    return f"{'' if complete else '≥ '}{amount:.{places}f}"


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m rest_gauntlet.legacy report")
    parser.add_argument("study")
    parser.add_argument("--cases", type=Path, required=True, help="the public question file")
    parser.add_argument("--home", type=Path, default=HOME)
    parser.add_argument("--models-file", type=Path, default=Path("config/models.toml"))
    parser.add_argument("--prices", type=Path, default=Path("config/prices.toml"))
    parser.add_argument("--out", type=Path, help="default: a folder in the study's own")
    parser.add_argument(
        "--without-pair", action="append", default=[], help="show the estimates without it too"
    )
    parser.add_argument(
        "--review", type=int, metavar="N", help="draw N runs of each kind for a person to read"
    )
    args = parser.parse_args(arguments)
    directory = study_directory(args.study, args.home)
    questions, freeze = load_questions(args.cases), read_freeze(directory)
    if freeze and questions.paired and paired_digest(questions.paired) != freeze.paired_sha256:
        print("the questions are not the ones that the study froze", file=sys.stderr)
        return 1
    study = load_graded(
        args.study,
        args.home,
        questions,
        ModelTable.load(args.models_file),
        PriceTable.load(args.prices),
        study_journal(args.study, args.home),
    )
    out = args.out or directory / "report"
    if args.review:
        count = write_packet(study, args.review, out / "review")
        print(f"{count} runs to read in {out / 'review'}. Keep them out of git")
    write_report(study, out, without=args.without_pair, plan_matches=_plan_matches(freeze))
    print(f"wrote {out / 'report.md'}")
    return 0


def _plan_matches(freeze: Freeze | None) -> bool | None:
    if freeze is None:
        return None
    return hashlib.sha256(PLAN.read_bytes()).hexdigest() == freeze.analysis_plan_sha256


def study_journal(study: str, home: Path) -> dict[str, Decimal]:
    """This study's part of the one journal for all studies, as USD by record_id."""
    path = home / "spend.jsonl"
    if not path.exists():
        return {}
    start = f"{study}/"
    return {
        run.removeprefix(start): usd
        for run, usd in read_journal(path).items()
        if run.startswith(start)
    }
