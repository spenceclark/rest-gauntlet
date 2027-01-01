"""The freeze that a sealed run needs, and the cost forecast that decides whether it fits the cap.

`freeze` writes `study.json`, with the whole schedule and a hash of every input, and
`freeze.json`, which ties it to the sealed set, the analysis plan and the budget. It never opens a
key file: whoever owns the keys gives their hash.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from rest_gauntlet.benchmark.setup import ROOT, git
from rest_gauntlet.contracts import ModelConfig, RunOutcome, StrategyId
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.runner import PriceTable, uncached_equivalent

from .fixture import HOME
from .profiles import Profile
from .run_cases import sealed_cases
from .run_execute import load_manifest, read_cell, save_manifest
from .run_ledger import spend_by_record, spend_by_study
from .run_plan import Stage, StudyManifest, StudyPlan, file_digest
from .study import StudyKey, StudyName, study_directory

ANALYSIS_PLAN = ROOT / "docs/legacy-analysis-plan.md"

type Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type Cell = tuple[Profile, str, StrategyId]


class CellCost(Contract):
    profile: Profile
    model: str
    strategy: StrategyId
    runs: int
    usd_per_run: Decimal
    uncached_usd_per_run: Decimal | None
    """If no input had been cached. Unknown for an assumed cost."""
    measured_runs: int
    """0 means that the cost was given by hand."""

    @property
    def usd(self) -> Decimal:
        return self.runs * self.usd_per_run


class Freeze(Contract):
    """`freeze.json`. Nothing in it says what a question or an answer is."""

    schema_version: Literal[1] = 1
    study: StudyName
    frozen_at: datetime
    commit: str
    study_sha256: Sha256
    """Of `study.json`: the schedule, the options and every input."""
    cases_sha256: Sha256
    """The questions. The same value as `cases` in each cell's manifest."""
    paired_sha256: Sha256
    """The questions with their pairs, strata, groups and exposures."""
    sealed_sha256: Sha256
    """Questions and keys together, as their owner gave it."""
    analysis_plan_sha256: Sha256
    reviews: dict[str, Sha256]
    """The exposure audit and other pilot reviews, by file name."""
    guided: dict[str, tuple[StrategyId, ...]]
    """The decision on the optional arms."""
    cap_usd: Decimal
    spent_usd: Decimal
    """By every study before this one."""
    forecast_usd: Decimal
    uncached_forecast_usd: Decimal | None
    forecast: tuple[CellCost, ...]
    pilots: tuple[StudyName, ...]
    model_versions: dict[str, tuple[str, ...]]
    """What each provider said that it ran in the pilots."""


def freeze_path(study: StudyName, home: Path = HOME) -> Path:
    return study_directory(study, home) / "freeze.json"


def forecast(
    schedule: Sequence[StudyKey],
    pilots: Sequence[StudyName],
    *,
    models: Mapping[str, ModelConfig],
    prices: PriceTable,
    assumed: Mapping[tuple[str, StrategyId], Decimal],
    home: Path = HOME,
) -> tuple[CellCost, ...]:
    """Each cell's measured mean, times its runs. An outage adds to the cost, but is not a run.

    Measured cost is the journal's, so a request of unknown cost counts at its worst case.
    """
    spent: defaultdict[Cell, Decimal] = defaultdict(Decimal)
    uncached: defaultdict[Cell, Decimal] = defaultdict(Decimal)
    finished: Counter[Cell] = Counter()
    for study in pilots:
        load_manifest(study, home)
        journal = spend_by_record(study, home)
        for profile in Profile:
            for record in read_cell(study, profile, home):
                cell = (profile, record.key.model, record.key.strategy)
                if cell[1] not in models:
                    continue
                spent[cell] += journal.get(record.record_id, Decimal(0))
                price = prices.find(models[cell[1]])
                for usage in record.usage:
                    uncached[cell] += uncached_equivalent(usage, price) or Decimal(0)
                finished[cell] += record.outcome is not RunOutcome.INFRASTRUCTURE_ERROR
    runs = Counter((key.profile, key.run.model, key.run.strategy) for key in schedule)
    costs, missing = [], []
    for cell, count in sorted(runs.items()):
        profile, model, strategy = cell
        measured = finished[cell]
        if measured:
            each, bare = spent[cell] / measured, uncached[cell] / measured
        elif (model, strategy) in assumed:
            each, bare = assumed[model, strategy], None
        else:
            missing.append(f"{model}/{strategy} on {profile}")
            continue
        costs.append(
            CellCost(
                profile=profile,
                model=model,
                strategy=strategy,
                runs=count,
                usd_per_run=each,
                uncached_usd_per_run=bare,
                measured_runs=measured,
            )
        )
    if missing:
        raise ValueError(f"no measured cost, and none assumed, for: {', '.join(missing)}")
    return tuple(costs)


def make_freeze(
    plan: StudyPlan,
    *,
    paired_sha256: str,
    sealed_sha256: str,
    reviews: Sequence[Path],
    pilots: Sequence[StudyName],
    assumed: Mapping[tuple[str, StrategyId], Decimal],
    cap: Decimal,
    home: Path = HOME,
    clean: bool | None = None,
) -> Freeze:
    """Writes the freeze, or raises ValueError with the reason why not."""
    path = freeze_path(plan.study, home)
    if path.exists():
        raise ValueError(f"{plan.study} is already frozen. A freeze is never replaced")
    cases = [question.case for question in plan.questions]
    if plan.stage is not Stage.SEALED or len(sealed_cases(cases)) != len(cases):
        raise ValueError("only a set of sealed questions can be frozen")
    if clean is None:
        clean = not git("status", "--porcelain").strip()
    if not clean:
        raise ValueError("commit or remove the uncommitted changes first")
    if not reviews:
        raise ValueError("give the review of the pilot, with its exposure audit")
    manifest = plan.manifest()
    costs = forecast(
        manifest.schedule,
        pilots,
        models=plan.models,
        prices=plan.prices,
        assumed=assumed,
        home=home,
    )
    spent = sum(spend_by_study(home).values(), Decimal(0))
    expected = sum((cost.usd for cost in costs), Decimal(0))
    if spent + expected > cap:
        raise ValueError(
            f"${spent:.2f} is spent and this needs about ${expected:.2f}, which passes the cap "
            f"of ${cap}. Drop the optional arms first, or change the design"
        )
    known = [c.runs * c.uncached_usd_per_run for c in costs if c.uncached_usd_per_run is not None]
    frozen = Freeze(
        study=plan.study,
        frozen_at=datetime.now(UTC),
        commit=git("rev-parse", "HEAD").strip(),
        study_sha256=manifest.digest(),
        cases_sha256=manifest.inputs["cases"],
        paired_sha256=paired_sha256,
        sealed_sha256=sealed_sha256,
        analysis_plan_sha256=file_digest(ANALYSIS_PLAN),
        reviews={review.name: file_digest(review) for review in reviews},
        guided=plan.options.guided,
        cap_usd=cap,
        spent_usd=spent,
        forecast_usd=expected,
        uncached_forecast_usd=sum(known, Decimal(0)) if len(known) == len(costs) else None,
        forecast=costs,
        pilots=tuple(pilots),
        model_versions=model_versions(pilots, home),
    )
    save_manifest(path.parent, manifest)
    # Rename last, so that half a freeze never counts.
    partial = path.with_suffix(".partial")
    partial.write_text(frozen.model_dump_json(indent=2), encoding="utf-8")
    partial.replace(path)
    return frozen


def load_freeze(study: StudyName, home: Path = HOME) -> Freeze:
    path = freeze_path(study, home)
    if not path.exists():
        raise ValueError(f"{study} holds sealed questions and is not frozen. Run `freeze` first")
    return Freeze.model_validate_json(path.read_bytes())


def check_freeze(manifest: StudyManifest, home: Path = HOME) -> Freeze:
    """Raises ValueError unless the study would run exactly as it was frozen."""
    frozen = load_freeze(manifest.study, home)
    if changed := load_manifest(manifest.study, home).changes(manifest):
        raise ValueError(f"not what was frozen, these changed: {', '.join(changed)}")
    if manifest.digest() != frozen.study_sha256:
        raise ValueError("study.json is not the one that was frozen")
    if manifest.inputs.get("pairs") != frozen.paired_sha256:
        raise ValueError("the pairs, strata, groups or exposures are not the frozen ones")
    if file_digest(ANALYSIS_PLAN) != frozen.analysis_plan_sha256:
        raise ValueError("the analysis plan changed after the freeze")
    return frozen


def model_versions(studies: Sequence[StudyName], home: Path = HOME) -> dict[str, tuple[str, ...]]:
    """What the providers said they ran, by our name for the model."""
    found: defaultdict[str, set[str]] = defaultdict(set)
    for study in studies:
        for profile in Profile:
            for record in read_cell(study, profile, home):
                for usage in record.usage:
                    if usage.error is None:
                        version = f"{usage.model_id} at {usage.upstream or usage.route}"
                        found[record.key.model].add(version)
    return {model: tuple(sorted(versions)) for model, versions in sorted(found.items())}
