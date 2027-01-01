from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from rest_gauntlet.contracts import Split, StrategyId
from rest_gauntlet.evaluation.cases import load_cases
from rest_gauntlet.legacy import run_freeze, run_plan
from rest_gauntlet.legacy.run_cases import PUBLISHED, sealed_cases
from rest_gauntlet.legacy.run_execute import StudyStop, load_manifest
from rest_gauntlet.legacy.run_freeze import Freeze, freeze_path, load_freeze, make_freeze
from rest_gauntlet.legacy.run_ledger import spend_by_study
from rest_gauntlet.legacy.run_plan import Stage, StudyPlan
from rest_gauntlet.legacy.run_schedule import GUIDED
from rest_gauntlet.legacy.study import study_directory

from .helpers import CAP, Provider, go, plan, recorded


@pytest.fixture(autouse=True)
def analysis_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(run_plan, "study_code_digest", lambda: "code")
    path = tmp_path / "analysis-plan.md"
    path.write_text("plan")
    monkeypatch.setattr(run_freeze, "ANALYSIS_PLAN", path)
    return path


def sealed(**changes: Any) -> StudyPlan:
    return plan(**{"study": "scored", "stage": Stage.SEALED, "split": Split.SCORED, **changes})


def freeze(wanted: StudyPlan, home: Path, **changes: Any) -> Freeze:
    review = home / "review.md"
    review.write_text("looked")
    options: dict[str, Any] = {
        "paired_sha256": wanted.extra["pairs"],
        "sealed_sha256": "a" * 64,
        "reviews": [review],
        "pilots": ["pilot-1"],
        "assumed": {},
        "cap": CAP,
        "home": home,
        "clean": True,
    }
    return make_freeze(wanted, **{**options, **changes})


async def test_a_sealed_study_runs_only_with_its_freeze(tmp_path: Path) -> None:
    await go(plan(), tmp_path)
    provider = Provider()
    with pytest.raises(ValueError, match="not frozen"):
        await go(sealed(), tmp_path, provider)
    assert provider.requests == 0
    assert not study_directory("scored", tmp_path).exists()

    frozen = freeze(sealed(), tmp_path)
    assert load_freeze("scored", tmp_path) == frozen
    manifest = load_manifest("scored", tmp_path)
    assert frozen.study_sha256 == manifest.digest()
    assert frozen.cases_sha256 == manifest.inputs["cases"]
    # The same size as the pilot, so the forecast is what the pilot cost.
    assert frozen.forecast_usd == pytest.approx(spend_by_study(tmp_path)["pilot-1"])
    assert frozen.model_versions == {
        name: ("claude-haiku-5-5 at anthropic",) for name in ("first", "second")
    }
    reason, said = await go(sealed(), tmp_path)
    assert reason is StudyStop.FINISHED
    assert len(recorded(tmp_path, "scored")) == 32
    assert "pair-" not in "".join(said)


async def test_anything_changed_after_the_freeze_is_refused(
    tmp_path: Path, analysis_plan: Path
) -> None:
    await go(plan(), tmp_path)
    freeze(sealed(), tmp_path)
    provider = Provider()
    with pytest.raises(ValueError, match="these changed: schedule, seed"):
        await go(sealed(options={"seed": 9}), tmp_path, provider)
    with pytest.raises(ValueError, match="these changed: pairs"):
        await go(sealed(extra={"pairs": "b" * 64}), tmp_path, provider)
    analysis_plan.write_text("another plan")  # noqa: ASYNC240
    with pytest.raises(ValueError, match="analysis plan changed"):
        await go(sealed(), tmp_path, provider)
    analysis_plan.write_text("plan")  # noqa: ASYNC240
    study = study_directory("scored", tmp_path) / "study.json"
    study.write_text(study.read_text().replace('"seed":1', '"seed":9', 1))
    with pytest.raises(ValueError, match="these changed: seed"):
        await go(sealed(), tmp_path, provider)
    with pytest.raises(ValueError, match="is frozen, so only"):
        await go(plan(study="scored"), tmp_path, provider)
    assert provider.requests == 0


async def test_what_cannot_be_frozen(tmp_path: Path) -> None:
    await go(plan(), tmp_path)
    for changes, reason in (
        ({"clean": False}, "uncommitted"),
        ({"reviews": []}, "review of the pilot"),
        ({"cap": Decimal("0.0001")}, "passes the cap"),
    ):
        with pytest.raises(ValueError, match=reason):
            freeze(sealed(), tmp_path, **changes)
    with pytest.raises(ValueError, match="only a set of sealed"):
        freeze(sealed(split=Split.DEV), tmp_path)
    with pytest.raises(ValueError, match="sealed_sha256"):
        freeze(sealed(), tmp_path, sealed_sha256="short")
    assert not freeze_path("scored", tmp_path).exists()
    assert not (study_directory("scored", tmp_path) / "study.json").exists()
    freeze(sealed(), tmp_path)
    with pytest.raises(ValueError, match="already frozen"):
        freeze(sealed(), tmp_path)


async def test_an_arm_without_a_pilot_needs_an_assumed_cost(tmp_path: Path) -> None:
    await go(plan(), tmp_path)
    wanted = sealed(options={"guided": {"first": GUIDED}})
    with pytest.raises(ValueError, match="none assumed, for: first/B on enterprise"):
        freeze(wanted, tmp_path)
    assumed = {("first", strategy): Decimal("0.01") for strategy in GUIDED}
    frozen = freeze(wanted, tmp_path, assumed=assumed)
    extra = [cost for cost in frozen.forecast if cost.strategy is not StrategyId.E]
    assert sum(cost.usd for cost in extra) == Decimal("0.12")
    assert frozen.uncached_forecast_usd is None
    assert frozen.guided == {"first": GUIDED}


async def test_raising_the_cap_later_does_not_raise_a_frozen_budget(tmp_path: Path) -> None:
    await go(plan(), tmp_path)
    spent = spend_by_study(tmp_path)["pilot-1"]
    freeze(sealed(), tmp_path, cap=spent * 2 + Decimal("0.001"))
    reason, _ = await go(sealed(), tmp_path, cap=Decimal(1000))
    assert reason is StudyStop.SPEND_CEILING


def test_part_1s_published_questions_are_development_material() -> None:
    cases = load_cases(PUBLISHED)
    assert len(cases) == 40
    assert sealed_cases(cases) == []
    changed = cases[0].model_copy(update={"question": "Something else?"})
    assert sealed_cases([changed, *cases[1:]]) == [cases[0].id]
    assert replace(plan(), questions=()).questions == ()
