"""From the files a schedule leaves behind to the written report."""

import csv
import random
import re
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from rest_gauntlet.analysis.__main__ import main
from rest_gauntlet.analysis.data import build_study, read_journal
from rest_gauntlet.analysis.report import write_report
from rest_gauntlet.contracts import Case, Category, RunOutcome, RunRecord, StrategyId
from rest_gauntlet.evaluation.__main__ import main as evaluation
from rest_gauntlet.evaluation.cases import cases_digest, check_used
from rest_gauntlet.evaluation.regrade import regrade
from rest_gauntlet.runner import Manifest, RunStore, SpendLedger

from .synthetic import (
    DIRECT,
    LIMITS,
    MODELS,
    PRICES,
    RIGHT,
    WRONG,
    case,
    key_for,
    random_records,
    record,
    study,
)

ROOT = Path(__file__).parents[2]
A, B = StrategyId.A, StrategyId.B
CASES = [case("q1"), case("q2"), case("none", Category.UNANSWERABLE)]


def tables(report: str) -> dict[str, list[list[str]]]:
    """The cells of each section's table, without the header."""
    found = {}
    for section in re.split(r"\n##+ ", report)[1:]:
        lines = [line for line in section.splitlines() if line.startswith("|")]
        found[section.splitlines()[0]] = [
            [value.strip() for value in line.strip("|").split("|")] for line in lines[2:]
        ]
    return found


def write_schedule(directory: Path, records: Sequence[RunRecord]) -> None:
    """Uses the real store, so this breaks if the scheduler's files change."""
    manifest = Manifest(seed=7, inputs={}, schedule=tuple(dict.fromkeys(r.key for r in records)))
    with RunStore.open(directory, manifest) as store:
        ledger = store.ledger(Decimal(100))
        for item in records:
            ledger.settle(ledger.reserve(item.record_id, Decimal(1)), Decimal("0.003"), "estimated")
            store.append(item)


def test_stored_runs_become_a_report(tmp_path: Path) -> None:
    rng = random.Random(3)
    chances = {A: dict.fromkeys(("q1", "q2", "none"), 0.5)}
    chances[B] = chances[A]
    write_schedule(tmp_path / "stage1", random_records(rng, CASES, chances))
    write_schedule(tmp_path / "stage2", random_records(rng, CASES, chances, models=["routed"]))
    SpendLedger(Decimal(100), tmp_path / "stage2/spend.jsonl").reserve("cut-off", Decimal(2))

    rows = [{"name": c.id, "inputs": c.model_dump(mode="json")} for c in CASES]
    (tmp_path / "cases.yaml").write_text(yaml.safe_dump({"name": "made-up", "cases": rows}))
    keys = [key_for(c).model_dump(mode="json") for c in CASES]
    (tmp_path / "keys.yaml").write_text(yaml.safe_dump({"keys": keys}))
    (tmp_path / "models.toml").write_text(
        "".join(
            "[[model]]\n"
            + "".join(
                f'{name} = "{value}"\n'
                for name, value in model.model_dump(mode="json", exclude={"settings"}).items()
                if value
            )
            for model in MODELS.model
        )
    )
    (tmp_path / "prices.toml").write_text(
        "".join(
            f'[[price]]\nroute = "{p.route}"\nmodel_id = "{p.model_id}"\n'
            + (f'upstream = "{p.upstream}"\n' if p.upstream else "")
            + f'source = "{p.source}"\nchecked = {p.checked}\n'
            "rates = { input = 1, cache_read = 0.1, output = 10 }\n"
            for p in PRICES.price
        )
    )
    stages = [str(tmp_path / name) for name in ("stage1", "stage2")]
    shared = ["--cases", str(tmp_path / "cases.yaml")]
    grades = str(tmp_path / "grades.jsonl")
    evaluation(
        [
            "grade",
            *(f"{stage}/records.jsonl" for stage in stages),
            *shared,
            "--keys",
            str(tmp_path / "keys.yaml"),
            "--out",
            grades,
        ]
    )

    needed = ["needed", "--labels", str(ROOT / "cases/operation-labels.yaml")]
    needed += ["--keys", str(tmp_path / "keys.yaml"), "--out", str(tmp_path / "needed.json")]
    assert evaluation(needed) == 0

    def run(out: str, order: list[str]) -> dict[str, bytes]:
        options = ["--grades", grades, "--models", str(tmp_path / "models.toml")]
        options += ["--prices", str(tmp_path / "prices.toml")]
        options += ["--limits", str(ROOT / "config/limits.toml")]
        options += ["--labels", str(ROOT / "cases/operation-labels.yaml")]
        options += ["--needed", str(tmp_path / "needed.json")]
        options += ["--effort", str(ROOT / "effort/log.csv"), "--out", str(tmp_path / out)]
        assert main([*order, *shared, *options]) == 0
        return {path.name: path.read_bytes() for path in (tmp_path / out).iterdir()}

    first = run("one", stages)
    assert first == run("two", stages)
    names = ("report.md", "cells.csv", "questions.csv", "comparisons.csv")
    assert first.keys() == {*names, "planned.csv", "distractors.csv"}
    assert b"\r" not in b"".join(first.values())

    report = first["report.md"].decode()
    assert "3 dev questions, 2 models and 2 strategies. 36 of 36 scheduled attempts" in report
    assert "$2.00 of it is from runs" in report
    assert "Made up?" not in report
    with (tmp_path / "one/cells.csv").open(encoding="utf-8", newline="") as file:
        cells = list(csv.DictReader(file))
    assert [(c["model"], c["strategy"]) for c in cells] == [
        ("direct", "A"),
        ("direct", "B"),
        ("routed", "A"),
        ("routed", "B"),
    ]
    accuracy = tables(report)["Accuracy and abstention"]
    for cell, row in zip(cells, accuracy, strict=True):
        assert row[3].startswith(f"{cell['passes']}/9 ")
        assert cell["reasoning_tokens"] == ""


def test_every_table_is_well_formed_when_cells_are_empty(tmp_path: Path) -> None:
    """A cell with only an outage has no rates, no latency and no cost per answer."""
    records = [record("q1", RunOutcome.INFRASTRUCTURE_ERROR), record("q1", WRONG, strategy=B)]
    data = study(CASES, records)
    write_report(data, LIMITS, tmp_path)
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    for line in report.splitlines():
        assert "nan" not in line.lower().split()
    found = tables(report)
    for title, rows in found.items():
        assert len({len(row) for row in rows}) <= 1, title
    assert found["Accuracy and abstention"][0][2:4] == ["0", "–"]  # noqa: RUF001
    assert found["Cost in USD"][1][2] == "not reported"
    assert found["Cost in USD"][1][-1] == "undefined"
    assert found["Differences between strategies (exploratory)"][0][2] == "too few questions"
    assert "ended in an outage and were not replaced: 1." in report


def test_gaps_are_disclosed(tmp_path: Path) -> None:
    records = [
        record("q1", RIGHT),
        record("q1", RIGHT, strategy=B),
        record("q1", RIGHT, model="routed"),
    ]
    changed = records[0].model_copy(update={"limits_sha256": "other"})
    absent = record("q2").key
    write_report(study(CASES, [changed, *records[1:]], unrecorded=[absent]), LIMITS, tmp_path)
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "Scheduled attempts with no record: 1." in report
    assert "routed with strategy B was never scheduled." in report
    assert "The runs used 2 different limits." in report
    assert "Some runs used other limits" in report


def test_ties_and_uniform_differences_are_not_overstated(tmp_path: Path) -> None:
    """Both came up in the first pilot: a shared p95, and pairs that agreed on every question."""
    records = [record(q, tools=17, strategy=s) for q in ("q1", "q2") for s in (A, B)]
    write_report(study(CASES, records), LIMITS, tmp_path)
    found = tables((tmp_path / "report.md").read_text(encoding="utf-8"))
    [tool_calls] = [row for row in found["Limits"] if row[0] == "Tool calls"]
    assert tool_calls[2] == "17 (direct A, direct B)"
    assert found["Differences between strategies (exploratory)"][0][2] == "+0.0 (no interval)"


def test_the_journal_reader_leaves_a_cut_off_line_alone(tmp_path: Path) -> None:
    path = tmp_path / "spend.jsonl"
    ledger = SpendLedger(Decimal(10), path)
    ledger.settle(ledger.reserve("one", Decimal(2)), Decimal("0.5"), "estimated")
    ledger.reserve("one", Decimal(3))
    with path.open("ab") as file:
        file.write(b'{"request": "x')
    before = path.read_bytes()
    assert read_journal(path) == {"one": Decimal("3.5")}
    assert path.read_bytes() == before


def test_changed_questions_are_refused_when_grading_and_reporting(tmp_path: Path) -> None:
    """A question that became answerable must not regrade runs from before."""
    before, after = case("none", Category.UNANSWERABLE), case("none")
    records = [record("none")]
    manifest = Manifest(
        seed=1, inputs={"cases": cases_digest([before])}, schedule=(records[0].key,)
    )
    # Other questions in the file do not matter.
    check_used([case("q1"), before], manifest)
    with RunStore.open(tmp_path / "run", manifest) as store:
        store.append(records[0])
    rows = [{"name": "none", "inputs": after.model_dump(mode="json")}]
    (tmp_path / "cases.yaml").write_text(yaml.safe_dump({"name": "made-up", "cases": rows}))
    keys = [key_for(after).model_dump(mode="json")]
    (tmp_path / "keys.yaml").write_text(yaml.safe_dump({"keys": keys}))
    arguments = ["grade", str(tmp_path / "run/records.jsonl"), "--out", str(tmp_path / "grades")]
    arguments += ["--cases", str(tmp_path / "cases.yaml"), "--keys", str(tmp_path / "keys.yaml")]
    with pytest.raises(ValueError, match="different version of the questions"):
        evaluation(arguments)
    assert not (tmp_path / "grades").exists()
    with pytest.raises(ValueError, match="different version of the questions"):
        build_study(
            manifests=[manifest],
            records=records,
            grades=regrade([after], [key_for(after)], records),
            cases=[after],
            models=MODELS,
            prices=PRICES,
        )


class TestMismatchedInputs:
    records = (record("q1"), record("q2"))

    def build(self, **changes: object) -> None:
        cases: list[Case] = CASES
        grades = regrade(cases, [key_for(c) for c in cases], self.records)
        inputs: dict[str, object] = {
            "manifests": [Manifest(seed=1, inputs={}, schedule=tuple(r.key for r in self.records))],
            "records": self.records,
            "grades": grades,
            "cases": cases,
            "models": MODELS,
            "prices": PRICES,
        }
        build_study(**(inputs | changes))  # type: ignore[arg-type]

    def test_matching_inputs_are_accepted(self) -> None:
        self.build()

    def test_missing_grades(self) -> None:
        with pytest.raises(ValueError, match="Grade the records again"):
            self.build(grades=[])

    def test_grades_from_before_a_replacement(self) -> None:
        old = record("q1", RunOutcome.INFRASTRUCTURE_ERROR, name="old")
        new = record("q1", name="new", replaces="old")
        keys = [key_for(c) for c in CASES]
        stale = [*regrade(CASES, keys, [old]), *regrade(CASES, keys, [record("q1", name="new")])]
        with pytest.raises(ValueError, match="out of date"):
            self.build(records=[old, new], grades=stale)

    def test_an_unscheduled_record(self) -> None:
        manifest = Manifest(seed=1, inputs={}, schedule=(self.records[0].key,))
        with pytest.raises(ValueError, match="not scheduled"):
            self.build(manifests=[manifest])

    def test_a_schedule_given_twice(self) -> None:
        manifest = Manifest(seed=1, inputs={}, schedule=tuple(r.key for r in self.records))
        with pytest.raises(ValueError, match="more than once"):
            self.build(manifests=[manifest, manifest])

    def test_a_model_without_a_price(self) -> None:
        other = DIRECT.model_copy(update={"model_id": "unpriced"})
        with pytest.raises(LookupError):
            self.build(models=MODELS.model_copy(update={"model": (other,)}))
