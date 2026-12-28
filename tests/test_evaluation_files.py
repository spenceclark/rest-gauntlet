import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic_evals import Dataset

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    CaseKey,
    Category,
    ListSpec,
    NeedsClarification,
    ReferenceRequest,
    RunKey,
    RunOutcome,
    RunRecord,
    ScalarSpec,
    Split,
    StrategyId,
)
from rest_gauntlet.evaluation.__main__ import main
from rest_gauntlet.evaluation.cases import SCORED_COUNTS, case_problems, load_cases
from rest_gauntlet.evaluation.dataset import MatchesKey, Output, build_dataset
from rest_gauntlet.evaluation.keys import digest, key_problems, load_keys
from rest_gauntlet.evaluation.regrade import read_records, regrade, to_jsonl

DATA = Path(__file__).parent / "data"
CASES_PATH, KEYS_PATH = DATA / "example-cases.yaml", DATA / "example-keys.yaml"
CASES, KEYS = load_cases(CASES_PATH), load_keys(KEYS_PATH)
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def record(case_id: str, answer: Any, record_id: str, attempt: int = 1) -> RunRecord:
    return RunRecord(
        record_id=record_id,
        key=RunKey(case_id=case_id, strategy=StrategyId.A, model="m", attempt=attempt),
        started_at=NOW,
        finished_at=NOW,
        outcome=RunOutcome.COMPLETED if answer else RunOutcome.MODEL_ERROR,
        answer=answer,
        limits_sha256="x",
        spec_sha256="x",
    )


RECORDS = [
    record("example-ranking", None, "r3"),
    record("example-count", Answered(value=13), "r2", attempt=2),
    record("example-count", Answered(value=12), "r1"),
    record("example-ambiguous", KEYS[2].expected, "r4"),
]


def test_example_files_load_and_fit_together() -> None:
    assert [case.id for case in CASES] == [key.case_id for key in KEYS]
    assert key_problems(CASES, KEYS) == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("  - name: example-count\n", "  - name: other\n"),
        ("    inputs:\n", "    expected_output: {status: answered, value: 12}\n    inputs:\n"),
        ("    inputs:\n", "    metadata: {hint: 12}\n    inputs:\n"),
        ("cases:\n", "evaluators: [EqualsExpected]\ncases:\n"),
        ("      split: dev\n", "      split: dev\n      sql: SELECT 1\n"),
    ],
)
def test_case_file_rejects_anything_private(tmp_path: Path, old: str, new: str) -> None:
    path = tmp_path / "cases.yaml"
    text = CASES_PATH.read_text("utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ValueError, match=r"cases\.yaml"):
        load_cases(path)


def test_loading_cases_does_not_load_the_answer_modules() -> None:
    code = (
        "import sys, rest_gauntlet.evaluation.cases\n"
        "private = {'keys', 'grading', 'dataset', 'regrade'}\n"
        "assert not {f'rest_gauntlet.evaluation.{m}' for m in private} & set(sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def answerable(expected: Any, spec: ScalarSpec | ListSpec, **changes: Any) -> tuple[Case, CaseKey]:
    case = CASES[0].model_copy(update={"id": "c", "answer_format": spec})
    fields: dict[str, Any] = {
        "case_id": "c",
        "expected": Answered(value=expected),
        "sql": "SELECT 1",
        "reference_requests": (ReferenceRequest(path="/api/part/"),),
    }
    return case, CaseKey(**(fields | changes))


INTEGER, DECIMAL = ScalarSpec(kind=AnswerKind.INTEGER), ScalarSpec(kind=AnswerKind.DECIMAL)


@pytest.mark.parametrize(
    ("expected", "spec", "changes", "problem"),
    [
        ("12", INTEGER, {}, "does not fit the format"),
        (12.5, DECIMAL, {}, "quoted strings"),
        (1, INTEGER, {"sql": None}, "needs SQL"),
        (1, INTEGER, {"reference_requests": ()}, "REST route"),
        (
            1,
            INTEGER,
            {"reference_requests": (ReferenceRequest(path="/api/settings/global/"),)},
            "out of scope",
        ),
        (1, INTEGER, {"tolerance": "1"}, "only applies to decimals"),
        ("1", DECIMAL, {"tolerance": "-1"}, "positive"),
        ("1", DECIMAL, {"tolerance": "NaN"}, "positive"),
        ("1", DECIMAL, {"tolerance": "about 1"}, "not a decimal"),
        (["1"], ListSpec(kind=AnswerKind.DECIMAL), {"tolerance": "1"}, "unordered list"),
    ],
)
def test_bad_keys_are_reported(
    expected: Any, spec: ScalarSpec | ListSpec, changes: dict[str, Any], problem: str
) -> None:
    case, key = answerable(expected, spec, **changes)
    (found,) = key_problems([case], [key])
    assert problem in found


def test_good_keys_have_no_problems() -> None:
    for expected, spec, changes in (
        (1, INTEGER, {}),
        ("1.50", DECIMAL, {"tolerance": "0.01"}),
        (["1"], ListSpec(kind=AnswerKind.DECIMAL, ordered=True), {"tolerance": "0.01"}),
    ):
        case, key = answerable(expected, spec, **changes)
        assert key_problems([case], [key]) == []


def test_every_case_needs_one_key_and_a_matching_category() -> None:
    assert key_problems(CASES, KEYS[1:]) == ["example-count: no key"]
    assert key_problems(CASES[1:], KEYS) == ["example-count: no such case"]
    assert "more than one key" in key_problems(CASES, [*KEYS, KEYS[0]])[0]
    swapped = CASES[2].model_copy(update={"category": Category.LOOKUP})
    assert "disagree" in key_problems([*CASES[:2], swapped], KEYS)[0]


def scored_set() -> list[Case]:
    return [
        CASES[0].model_copy(
            update={"id": f"{c.name.lower()}-{i}", "split": Split.SCORED, "category": c}
        )
        for c, count in SCORED_COUNTS.items()
        for i in range(count)
    ]


def test_split_rules() -> None:
    cases = scored_set()
    assert len(cases) == 40
    assert case_problems(cases) == []
    assert "has 5 cases, not 6" in case_problems(cases[1:])[0]
    assert "both splits" in case_problems(cases, ["example-stock-count"])[0]
    assert "exactly one split" in case_problems([*cases, CASES[0]])[0]
    problems = case_problems(CASES)
    assert "3 development cases, not 10" in problems[0]
    assert len(problems) == 1 + 4


def test_decimals_and_rankings_need_a_note() -> None:
    first, *rest = scored_set()
    for spec in (DECIMAL, ListSpec(kind=AnswerKind.INTEGER, ordered=True)):
        for note, count in ((None, 1), ("Largest first, two decimal places.", 0)):
            noted = spec.model_copy(update={"note": note})
            changed = first.model_copy(update={"answer_format": noted})
            assert len(case_problems([changed, *rest])) == count


def test_digest_ignores_order_but_not_content() -> None:
    assert digest(CASES, KEYS) == digest(CASES[::-1], KEYS[::-1])
    changed = KEYS[0].model_copy(update={"expected": Answered(value=13)})
    assert digest(CASES, KEYS) != digest(CASES, [changed, *KEYS[1:]])


def test_regrading_is_repeatable_whatever_the_record_order() -> None:
    first = regrade(CASES, KEYS, RECORDS)
    assert [(g.record_id, g.verdict) for g in first] == [
        ("r4", "correct_abstention"),
        ("r1", "correct_answer"),
        ("r2", "wrong_answer"),
        ("r3", "model_error"),
    ]
    assert to_jsonl(first) == to_jsonl(regrade(CASES, KEYS, RECORDS[::-1]))


def outage(record_id: str, replaces: str | None = None) -> RunRecord:
    changes = {"outcome": RunOutcome.INFRASTRUCTURE_ERROR, "replaces": replaces}
    return record("example-count", None, record_id).model_copy(update=changes)


def rerun(replaces: str | None, record_id: str = "new", attempt: int = 1) -> RunRecord:
    answered = record("example-count", Answered(value=12), record_id, attempt)
    return answered.model_copy(update={"replaces": replaces})


def test_only_the_latest_replacement_is_scored(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records = [outage("o1"), outage("o2", "o1"), rerun("o2")]
    for order in (records, records[::-1]):
        grades = {g.record_id: g for g in regrade(CASES, KEYS, order)}
        assert {i: g.superseded_by for i, g in grades.items()} == {
            "o1": "o2",
            "o2": "new",
            "new": None,
        }
        assert grades["new"].passed
    path = tmp_path / "records.jsonl"
    path.write_text("".join(f"{r.model_dump_json()}\n" for r in records), encoding="utf-8")
    files = ["--cases", str(CASES_PATH), "--keys", str(KEYS_PATH)]
    assert main(["grade", str(path), "--out", str(tmp_path / "out"), *files]) == 0
    printed = capsys.readouterr().out
    assert "1  correct_answer" in printed
    assert "infrastructure_error" not in printed
    assert "2  replaced outages" in printed


@pytest.mark.parametrize(
    ("records", "problem"),
    [
        ([record("example-count", Answered(value=13), "bad"), rerun("bad")], "only replace"),
        ([outage("o1"), rerun("o1", attempt=2)], "only replace"),
        ([rerun("gone")], "missing record"),
        ([outage("o1"), rerun("o1"), rerun("o1", "newer")], "replaced twice"),
        ([outage("o1"), rerun(None)], "2 current records"),
        ([outage("o1", "o2"), outage("o2", "o1")], "0 current records"),
    ],
)
def test_invalid_replacements_stop_regrading(records: list[RunRecord], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        regrade(CASES, KEYS, records)


def test_regrading_refuses_doubtful_input() -> None:
    with pytest.raises(ValueError, match="twice"):
        regrade(CASES, KEYS, [RECORDS[0], RECORDS[0]])
    with pytest.raises(ValueError, match="unknown case"):
        regrade(CASES, KEYS, [record("nope", None, "r")])
    with pytest.raises(ValueError, match="no key"):
        regrade(CASES, KEYS[1:], RECORDS)


async def test_pydantic_evals_gives_the_same_scores(tmp_path: Path) -> None:
    path = tmp_path / "graded.yaml"
    build_dataset("example", CASES, KEYS).to_file(path, custom_evaluator_types=[MatchesKey])
    dataset = Dataset[Case, Output, None].from_file(path, custom_evaluator_types=[MatchesKey])
    stored = {r.key.case_id: r for r in RECORDS if r.record_id != "r2"}

    async def replay(case: Case) -> Output:
        return stored[case.id]

    report = await dataset.evaluate(replay, progress=False)
    assert not report.failures
    assert not any(row.evaluator_failures for row in report.cases)
    grades = {g.key.case_id: g for g in regrade(CASES, KEYS, stored.values())}
    assert len(report.cases) == len(grades)
    for row in report.cases:
        assert row.assertions["passed"].value == grades[row.name].passed
        assert row.labels["verdict"].value == grades[row.name].verdict


@pytest.mark.parametrize(("value", "passed"), [("10.01", True), ("10.02", False)])
async def test_a_saved_dataset_keeps_the_tolerance(
    tmp_path: Path, value: str, passed: bool
) -> None:
    case, key = answerable("10.00", DECIMAL, tolerance="0.01")
    path = tmp_path / "graded.yaml"
    build_dataset("example", [case], [key]).to_file(path, custom_evaluator_types=[MatchesKey])
    dataset = Dataset[Case, Output, None].from_file(path, custom_evaluator_types=[MatchesKey])

    async def replay(case: Case) -> Output:
        return record(case.id, Answered(value=value), "r")

    (row,) = (await dataset.evaluate(replay, progress=False)).cases
    assert not row.evaluator_failures
    assert row.assertions["passed"].value is passed


def test_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = ["--cases", str(CASES_PATH), "--keys", str(KEYS_PATH)]
    records, out = tmp_path / "records.jsonl", tmp_path / "grades.jsonl"
    records.write_text("".join(f"{r.model_dump_json()}\n" for r in RECORDS), encoding="utf-8")
    assert read_records([records]) == RECORDS
    command = ["grade", str(records), "--out", str(out), *files]
    assert main(command) == 0
    assert main([*command, "--verify"]) == 0
    out.write_text(out.read_text("utf-8").replace("wrong_answer", "correct_answer"), "utf-8")
    assert main([*command, "--verify"]) == 1
    assert main(["check", *files]) == 1
    assert "3 development cases, not 10" in capsys.readouterr().err


def test_check_accepts_a_complete_set(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cases = [case.model_copy(update={"answer_format": INTEGER}) for case in scored_set()]
    abstain = KEYS[2].expected
    assert isinstance(abstain, NeedsClarification)
    keys = [
        KEYS[2].model_copy(update={"case_id": c.id})
        if c.category is Category.UNANSWERABLE
        else KEYS[0].model_copy(update={"case_id": c.id})
        for c in cases
    ]
    case_file, key_file = tmp_path / "cases.json", tmp_path / "keys.yaml"
    rows = ",".join(f'{{"name":"{c.id}","inputs":{c.model_dump_json()}}}' for c in cases)
    case_file.write_text(f'{{"cases":[{rows}]}}', encoding="utf-8")
    key_file.write_text(
        f'{{"keys":[{",".join(k.model_dump_json() for k in keys)}]}}', encoding="utf-8"
    )
    templates = tmp_path / "templates.txt"
    templates.write_text("dev-only\n", encoding="utf-8")
    files = ["--cases", str(case_file), "--keys", str(key_file)]
    assert main(["check", *files, "--other-templates", str(templates)]) == 0
    assert digest(cases, keys) in capsys.readouterr().out
    templates.write_text("dev-only\nexample-stock-count\n", encoding="utf-8")
    assert main(["check", *files, "--other-templates", str(templates)]) == 1
