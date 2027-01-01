"""A whole study with the real run loop, gateway and facade, and a scripted provider."""

import asyncio
import json
import subprocess
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from runner.helpers import LIMITS

from rest_gauntlet.benchmark.run import STOP_FILE
from rest_gauntlet.contracts import RunOutcome, Split, StrategyId
from rest_gauntlet.legacy import run_execute, run_plan
from rest_gauntlet.legacy.contract import PassThrough, PublicBody
from rest_gauntlet.legacy.profiles import ApiContract, Profile
from rest_gauntlet.legacy.run_execute import (
    StudyStop,
    load_manifest,
    read_traces,
)
from rest_gauntlet.legacy.run_ledger import (
    load_cap,
    open_ledger,
    spend_by_record,
    spend_by_study,
)
from rest_gauntlet.legacy.run_plan import Options, Stage, load_study_strategies, study_code_digest
from rest_gauntlet.legacy.run_schedule import GUIDED
from rest_gauntlet.legacy.run_status import exposure_report, study_status
from rest_gauntlet.legacy.study import cell_directory, study_directory
from rest_gauntlet.runner import Manifest, SpendCeilingReached

from .helpers import MODELS, RECORDS, SPECS, FakeCopies, Provider, go, paired_cases, plan, recorded


@pytest.fixture(autouse=True)
def _same_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """So that editing a file while the tests run does not fail a resume."""
    monkeypatch.setattr(run_plan, "study_code_digest", lambda: "code")


async def test_a_study_fills_four_directories_from_one_schedule(tmp_path: Path) -> None:
    wanted = plan(options={"guided": {"first": GUIDED}})
    reason, said = await go(wanted, tmp_path)
    assert reason is StudyStop.FINISHED
    found = recorded(tmp_path)
    manifest = load_manifest("pilot-1", tmp_path)
    assert set(found) == set(manifest.schedule)
    assert len(found) == 4 * 4 * 2 + 4 * 3
    assert {r.outcome for records in found.values() for r in records} == {RunOutcome.COMPLETED}
    for profile in Profile:
        directory = cell_directory("pilot-1", profile, tmp_path)
        cell = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
        assert cell.inputs["spec"] == SPECS[profile.contract].sha256
        assert cell.inputs["records"] == RECORDS[profile.records]
        assert cell.inputs["cases"] == manifest.inputs["cases"]
        for key, (record,) in found.items():
            if key.profile is profile:
                assert record.spec_sha256 == cell.inputs["spec"]
        traces = read_traces("pilot-1", profile, tmp_path)
        assert {t.profile for run in traces.values() for t in run.traces} == {profile}
        assert all(len(run.traces) == 1 for run in traces.values())
    spent = spend_by_record("pilot-1", tmp_path)
    assert set(spent) == {record.record_id for (record,) in found.values()}
    assert "All of Part 2 has spent" in said[-1]


async def test_an_interrupted_study_resumes_without_repeats(tmp_path: Path) -> None:
    provider = Provider()
    provider.hang_at = 11
    task = asyncio.create_task(go(plan(concurrency=1), tmp_path, provider))
    await provider.hanging.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    before = recorded(tmp_path)
    assert len(before) == 5
    # Then a crash part-way through writing a record and a cost.
    for path in (cell_directory("pilot-1", Profile.CLEAN, tmp_path) / "records.jsonl",):
        with path.open("ab") as file:
            file.write(b'{"record_id": "torn')
    with (tmp_path / "spend.jsonl").open("ab") as file:
        file.write(b'{"request": "torn')

    again = Provider()
    reason, said = await go(plan(concurrency=1), tmp_path, again)
    assert reason is StudyStop.FINISHED
    assert said[0].startswith("27 runs to do, 32 in the schedule")
    assert again.requests == 2 * 27
    after = recorded(tmp_path)
    assert all(len(records) == 1 for records in after.values())
    assert set(after) == set(load_manifest("pilot-1", tmp_path).schedule)
    assert all(after[key] == records for key, records in before.items())
    # What the interrupted run cost still counts, and stands at its worst case.
    assert len(spend_by_record("pilot-1", tmp_path)) == 33

    third = Provider()
    assert (await go(plan(concurrency=1), tmp_path, third))[0] is StudyStop.FINISHED
    assert third.requests == 0


async def test_runs_follow_the_schedule_across_profiles(tmp_path: Path) -> None:
    await go(plan(concurrency=1), tmp_path)
    records = [(r.started_at, key) for key, (r,) in recorded(tmp_path).items()]
    order = [key for _, key in sorted(records, key=lambda item: item[0])]
    assert order == list(load_manifest("pilot-1", tmp_path).schedule)
    assert len({key.profile for key in order[:8]}) == 4


async def test_a_stop_file_lets_runs_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("rest_gauntlet.benchmark.run._STOP_POLL_SECONDS", 0.001)
    provider = Provider()
    provider.on_request = lambda: (study_directory("pilot-1", tmp_path) / STOP_FILE).touch()
    reason, _ = await go(plan(), tmp_path, provider)
    assert reason is StudyStop.REQUESTED
    assert 0 < len(recorded(tmp_path)) < 32


CHANGES: list[tuple[str, dict[str, Any]]] = [
    ("cases, pairs, schedule", {"pairs": 3}),
    ("limits", {"limits": LIMITS.model_copy(update={"tool_calls": 7})}),
    (
        "model first",
        {
            "models": MODELS
            | {"first": MODELS["first"].model_copy(update={"settings": {"max_tokens": 9}})}
        },
    ),
    ("concurrency", {"concurrency": 3}),
    ("records of dirty, records of enterprise", {"records": {**RECORDS, "modified": "3" * 64}}),
    (
        "spec of enterprise, spec of legacy",
        {
            "specs": {
                **SPECS,
                ApiContract.LEGACY: replace(SPECS[ApiContract.LEGACY], sha256="e" * 64),
            }
        },
    ),
    ("schedule, seed", {"options": {"seed": 2}}),
    ("stage", {"stage": Stage.PREFLIGHT}),
]


@pytest.mark.parametrize(("names", "change"), CHANGES, ids=[name for name, _ in CHANGES])
async def test_a_changed_input_is_refused_by_name(
    tmp_path: Path, names: str, change: dict[str, Any]
) -> None:
    run_execute.save_manifest(study_directory("pilot-1", tmp_path), plan().manifest())
    provider = Provider()
    with pytest.raises(ValueError, match=f"these changed: {names}$"):
        await go(plan(**change), tmp_path, provider)
    assert provider.requests == 0


async def test_changed_code_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_execute.save_manifest(study_directory("pilot-1", tmp_path), plan().manifest())
    monkeypatch.setattr(run_plan, "study_code_digest", lambda: "other")
    with pytest.raises(ValueError, match=r"these changed: code$"):
        await go(plan(), tmp_path)


def test_profiles_that_do_not_differ_are_refused() -> None:
    same = dict.fromkeys(RECORDS, "1" * 64)
    with pytest.raises(ValueError, match="two records are the same"):
        plan(records=same).manifest()
    with pytest.raises(ValueError, match="two API contracts are the same"):
        plan(specs=dict.fromkeys(SPECS, SPECS[ApiContract.ORIGINAL])).manifest()


async def test_outages_are_replaced_on_request_up_to_three_times(tmp_path: Path) -> None:
    wanted = plan(pairs=1, concurrency=1)
    provider = Provider()
    provider.down = {3}
    assert (await go(wanted, tmp_path, provider))[0] is StudyStop.FINISHED
    (lost,) = [k for k, rs in recorded(tmp_path).items() if rs[0].outcome != "completed"]
    for _ in range(3):
        failing = Provider()
        failing.down = {1}
        reason, said = await go(wanted, tmp_path, failing, replace_outages=True)
        assert (reason, failing.requests) == (StudyStop.FINISHED, 1)
        assert said[0].startswith("1 runs to do")
    records = recorded(tmp_path)[lost]
    assert [r.replaces for r in records] == [None, *(r.record_id for r in records[:3])]
    assert sum(len(rs) for rs in recorded(tmp_path).values()) == 16 + 3
    # Each record has traces of its own, although all four share one key.
    traces = read_traces("pilot-1", lost.profile, tmp_path)
    assert {r.record_id for r in records} <= set(traces)

    unused = Provider()
    _, said = await go(wanted, tmp_path, unused, replace_outages=True)
    assert said[0].startswith("0 runs to do")
    assert unused.requests == 0
    assert "1 are missing after 3" in study_status("pilot-1", tmp_path)


async def test_a_model_that_keeps_failing_stops_every_profile(tmp_path: Path) -> None:
    provider = Provider()
    provider.down = set(range(1, 100))
    reason, _ = await go(plan(concurrency=1), tmp_path, provider)
    assert reason is StudyStop.PROVIDER_FAILURES
    assert max(Counter(k.run.model for k in recorded(tmp_path)).values()) == 5


async def test_the_cap_covers_every_study_together(tmp_path: Path) -> None:
    await go(plan(pairs=1), tmp_path)
    spent = spend_by_study(tmp_path)["pilot-1"]
    assert spent > 0
    # Room for one more study of this size, but not for two. A request reserves about $0.005.
    cap = spent * 2 + Decimal("0.03")
    assert (await go(plan(pairs=1, study="replay"), tmp_path, cap=cap))[0] is StudyStop.FINISHED
    dear = Provider(output_tokens=4000)
    reason, _ = await go(plan(study="third"), tmp_path, dear, cap=cap)
    assert reason is StudyStop.SPEND_CEILING
    assert 0 < len(recorded(tmp_path, "third")) < 32
    assert sum(spend_by_study(tmp_path).values()) <= cap


async def test_a_study_can_have_a_lower_ceiling_of_its_own(tmp_path: Path) -> None:
    await go(plan(pairs=1), tmp_path)
    before = sum(spend_by_study(tmp_path).values())
    with open_ledger("other", Decimal(50), tmp_path, Decimal("0.5")) as ledger:
        assert ledger.ceiling == before + Decimal("0.5")
        ledger.reserve("run", Decimal("0.4"))
        with pytest.raises(SpendCeilingReached):
            ledger.reserve("run", Decimal("0.2"))
    # Resuming does not give it a new allowance.
    with open_ledger("other", Decimal(50), tmp_path, Decimal("0.5")) as ledger:
        assert ledger.ceiling == before + Decimal("0.5")
        assert ledger.total == before + Decimal("0.4")


def test_two_studies_cannot_run_at_once(tmp_path: Path) -> None:
    with (
        open_ledger("one", Decimal(50), tmp_path),
        pytest.raises(RuntimeError, match="in use"),
        open_ledger("two", Decimal(50), tmp_path),
    ):
        pass


def test_the_configured_cap_is_the_owners() -> None:
    assert load_cap() == 50


async def test_a_facade_fault_stops_the_study(tmp_path: Path) -> None:
    class Broken(PassThrough):
        def body(
            self, path: str, params: httpx2.QueryParams, status_code: int, text: str
        ) -> PublicBody:
            raise KeyError("no such mapping")

    reason, _ = await go(plan(concurrency=1), tmp_path, environment=FakeCopies(Broken()))
    assert reason is StudyStop.FACADE_FAULT
    assert len(recorded(tmp_path)) == 1
    assert "1 facade faults" in study_status("pilot-1", tmp_path)


async def test_the_fixture_is_checked_before_and_after(tmp_path: Path) -> None:
    provider, copies = Provider(), FakeCopies()
    copies.broken_after = 0
    with pytest.raises(RuntimeError, match="not as recorded"):
        await go(plan(pairs=1), tmp_path, provider, environment=copies)
    assert provider.requests == 0
    copies = FakeCopies()
    copies.broken_after = 1
    with pytest.raises(RuntimeError, match="stopped \\(finished\\), and then the fixture"):
        await go(plan(pairs=1), tmp_path, provider, environment=copies)
    starts = (study_directory("pilot-1", tmp_path) / "starts.jsonl").read_text().splitlines()
    assert json.loads(starts[-1])["fixture"] == "changed"


async def test_the_status_and_log_of_a_sealed_run_name_no_question(tmp_path: Path) -> None:
    said: list[str] = []
    show = run_execute._progress(Stage.SEALED, 1, _ledger(tmp_path), said.append)
    await go(plan(pairs=1), tmp_path)
    (key, (record,)), *_ = recorded(tmp_path).items()
    show(key, record)
    text = said[0] + study_status("pilot-1", tmp_path)
    assert "pair-" not in text
    assert "completed 2" in text
    assert key.profile not in said[0]


def _ledger(home: Path) -> Any:
    with open_ledger("x", Decimal(1), home) as ledger:
        return ledger


async def test_exposure_comes_from_the_traces(tmp_path: Path) -> None:
    class Marks(PassThrough):
        def body(
            self, path: str, params: httpx2.QueryParams, status_code: int, text: str
        ) -> PublicBody:
            return PublicBody(text, ("rename",))

    wanted = plan(pairs=1)
    expecting = replace(
        wanted,
        questions=[replace(q, exposures=("rename", "merger")) for q in wanted.questions],
    )
    await go(expecting, tmp_path, environment=FakeCopies(Marks()))
    report = exposure_report("pilot-1", expecting.questions, SPECS, tmp_path)
    assert "| pair-0-focal | clean | 2 | rename x2 | merger | 2 | 0 | 0 | 0 | 0 | 0 |" in report
    assert report.count("| pair-0-control |") == 4


def test_the_code_digest_leaves_out_grading_and_reporting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    legacy = tmp_path / "src/rest_gauntlet/legacy"
    (legacy / "analysis").mkdir(parents=True)
    (legacy / "facade.py").write_text("1")
    before = study_code_digest(tmp_path)
    for name in ("case_checks.py", "grading.py", "report.py", "demo.py", "analysis/estimates.py"):
        (legacy / name).write_text("1")
    assert study_code_digest(tmp_path) == before
    seen = {before}
    for name in ("facade.py", "run_execute.py", "run_cases.py", "interface.py"):
        (legacy / name).write_text("2")
        seen.add(study_code_digest(tmp_path))
    assert len(seen) == 5


def test_part_1s_c_and_d_are_never_used(monkeypatch: pytest.MonkeyPatch) -> None:
    assert list(load_study_strategies([StrategyId.E, StrategyId.B])) == ["E", "B"]
    assert list(load_study_strategies(GUIDED)) == ["B", "C", "D"]
    monkeypatch.setattr(run_plan, "_GUIDANCE", "rest_gauntlet.legacy.not_there")
    with pytest.raises(RuntimeError, match="not built yet"):
        load_study_strategies([StrategyId.C])


async def test_sealed_questions_cannot_run_as_development(tmp_path: Path) -> None:
    provider = Provider()
    with pytest.raises(ValueError, match="not frozen"):
        await go(plan(split=Split.SCORED), tmp_path, provider)
    assert provider.requests == 0


def test_an_option_list_needs_a_model() -> None:
    with pytest.raises(ValueError, match="models"):
        Options(models=(), attempts=1, seed=1)
    assert len(paired_cases(3)) == 6
