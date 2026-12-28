from datetime import date
from pathlib import Path

import pytest

from rest_gauntlet.contracts import Route
from rest_gauntlet.doctor import run_checks
from rest_gauntlet.effort import Bucket, EffortEntry, append_entry, read_log

ROOT = Path(__file__).parents[1]


def test_committed_effort_log_is_valid() -> None:
    assert read_log(ROOT / "effort/log.csv")


def test_effort_entries_round_trip(tmp_path: Path) -> None:
    entry = EffortEntry(
        date=date(2026, 1, 1),
        phase="1",
        bucket=Bucket.SHARED,
        hands_on_minutes=1,
        agent_minutes=2,
        changed_lines=3,
        manual_corrections=0,
        note='has "quotes", and commas',
    )
    path = tmp_path / "log.csv"
    append_entry(path, entry)
    append_entry(path, entry)
    assert read_log(path) == [entry, entry]


def test_doctor_reports_keys_without_showing_them(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(Route.OPENAI.api_key_env, "sk-secret")
    monkeypatch.setenv(Route.ANTHROPIC.api_key_env, " ")
    checks = {check.name: check for check in run_checks()}
    assert checks["OPENAI_API_KEY"].ok
    assert not checks["ANTHROPIC_API_KEY"].ok
    assert "sk-secret" not in repr(checks)
