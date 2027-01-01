"""Grades and reports a study that the real runner left on disk, so the two agree on its files."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest
from runner.helpers import PRICES

from rest_gauntlet.analysis.data import ModelTable
from rest_gauntlet.legacy import run_plan
from rest_gauntlet.legacy.analysis.data import (
    GRADES,
    SUMMARY,
    GradedStudy,
    load_graded,
    read_cells,
    read_freeze,
)
from rest_gauntlet.legacy.analysis.exposure import exposures
from rest_gauntlet.legacy.analysis.questions import paired_set
from rest_gauntlet.legacy.analysis.usage import usages
from rest_gauntlet.legacy.contract import PassThrough, PublicBody
from rest_gauntlet.legacy.grading import grade_study, to_jsonl
from rest_gauntlet.legacy.report import markdown
from rest_gauntlet.legacy.run_execute import StudyStop
from rest_gauntlet.legacy.run_freeze import Freeze, freeze_path
from rest_gauntlet.legacy.run_ledger import spend_by_record
from rest_gauntlet.legacy.study import study_directory

from ..runs.helpers import MODELS, FakeCopies, go, paired_cases, plan
from .made_up import RIGHT, keys_for


@pytest.fixture(autouse=True)
def _same_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_plan, "study_code_digest", lambda: "code")


def graded_from_disk(home: Path) -> GradedStudy:
    questions = paired_set(paired_cases(2))
    keys = [keys_for(case.id, RIGHT, RIGHT) for case in questions.cases]
    rows, grading = grade_study("pilot-1", questions, keys, read_cells("pilot-1", home))
    directory = study_directory("pilot-1", home)
    (directory / GRADES).write_text(to_jsonl(rows), "utf-8")
    (directory / SUMMARY).write_text(grading.model_dump_json(), "utf-8")
    models = ModelTable(model=tuple(MODELS.values()))
    journal = spend_by_record("pilot-1", home)
    return load_graded("pilot-1", home, questions, models, PRICES, journal)


async def test_what_the_runner_leaves_can_be_graded_and_reported(tmp_path: Path) -> None:
    assert (await go(plan(), tmp_path))[0] is StudyStop.FINISHED
    study = graded_from_disk(tmp_path)
    assert (len(study.graded), study.grading.unfinished) == (32, 0)
    assert None not in study.scores().values()
    assert set(study.journal) == set(study.graded)
    # One request in each run.
    assert [(e.requests, e.faults) for e in exposures(study)] == [(8, 0)] * 4
    assert "The facade never failed." in markdown(study, usages(study))


async def test_a_facade_fault_reaches_the_report(tmp_path: Path) -> None:
    class Broken(PassThrough):
        def body(
            self, path: str, params: httpx2.QueryParams, status_code: int, text: str
        ) -> PublicBody:
            raise KeyError("no such mapping")

    stopped, _ = await go(plan(concurrency=1), tmp_path, environment=FakeCopies(Broken()))
    assert stopped is StudyStop.FACADE_FAULT
    study = graded_from_disk(tmp_path)
    assert sum(e.faults for e in exposures(study)) == 1
    assert study.grading.unfinished == 31


def test_the_runners_freeze_can_be_read(tmp_path: Path) -> None:
    hashes = {
        name: f"{number}" * 64
        for number, name in enumerate(
            ("study", "cases", "paired", "sealed", "analysis_plan"), start=1
        )
    }
    frozen = Freeze(
        study="scored",
        frozen_at=datetime(2027, 1, 1, tzinfo=UTC),
        commit="c",
        reviews={},
        guided={},
        cap_usd=Decimal(50),
        spent_usd=Decimal(0),
        forecast_usd=Decimal(1),
        uncached_forecast_usd=None,
        forecast=(),
        pilots=(),
        model_versions={},
        **{f"{name}_sha256": value for name, value in hashes.items()},
    )
    path = freeze_path("scored", tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(frozen.model_dump_json(), "utf-8")
    found = read_freeze(path.parent)
    assert found is not None
    assert found.sealed_sha256 == hashes["sealed"]
    assert found.analysis_plan_sha256 == hashes["analysis_plan"]
    assert found.paired_sha256 == hashes["paired"]
