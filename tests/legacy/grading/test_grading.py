"""Each profile is graded with its own keys, and runs that do not belong together are refused."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from rest_gauntlet.contracts import Answered, Category, RunOutcome, Split
from rest_gauntlet.legacy.__main__ import main
from rest_gauntlet.legacy.analysis.answers import sealed_digest
from rest_gauntlet.legacy.analysis.data import CellFiles, Ending
from rest_gauntlet.legacy.analysis.questions import paired_set, replay_set
from rest_gauntlet.legacy.cases import Stratum
from rest_gauntlet.legacy.grading import cell_problems, grade_study
from rest_gauntlet.legacy.profiles import Profile
from rest_gauntlet.legacy.study import study_directory

from .made_up import (
    MISSING,
    OTHER,
    RIGHT,
    TERM,
    WHICH,
    WRONG,
    cells,
    dev_set,
    expected_answers,
    graded,
    keys_for,
    record,
    whole_set,
    write_set,
    write_study,
)


def test_the_same_answer_is_right_in_one_profile_and_wrong_in_another() -> None:
    questions, keys = dev_set()
    study = graded(questions, keys, cells(questions, lambda *_: RIGHT, models=["direct"]))
    endings = {
        (a.condition.profile, a.case_id): study.ending(run) for a, run in study.current().items()
    }
    assert endings[Profile.CLEAN, "records-0-focal"] is Ending.ANSWER
    assert endings[Profile.LEGACY, "records-0-focal"] is Ending.ANSWER
    assert endings[Profile.DIRTY, "records-0-focal"] is Ending.WRONG
    assert endings[Profile.ENTERPRISE, "records-0-focal"] is Ending.WRONG
    assert all(endings[p, "records-0-control"] is Ending.ANSWER for p in Profile)


@pytest.mark.parametrize(
    ("expected", "given", "ending"),
    [
        (RIGHT, RIGHT, Ending.ANSWER),
        (TERM, TERM, Ending.CLARIFICATION),
        (MISSING, MISSING, Ending.UNAVAILABLE),
        (RIGHT, WRONG, Ending.WRONG),
        (MISSING, RIGHT, Ending.WRONG),
        (RIGHT, MISSING, Ending.UNNECESSARY),
        (TERM, WHICH, Ending.WRONG_ABSTENTION),
        (RIGHT, RunOutcome.MODEL_ERROR, Ending.EXECUTION),
        (RIGHT, RunOutcome.INFRASTRUCTURE_ERROR, Ending.OUTAGE),
    ],
)
def test_endings(expected: object, given: object, ending: Ending) -> None:
    questions, _ = whole_set({Stratum.ROUTINE: 1})
    asked = paired_set(questions[:1])
    keys = [keys_for(questions[0].case.id, expected, expected)]  # type: ignore[arg-type]
    study = graded(asked, keys, cells(asked, lambda *_: given))  # type: ignore[arg-type]
    assert {study.ending(run) for run in study.current().values()} == {ending}


def test_a_replacement_counts_and_the_outage_does_not() -> None:
    questions, keys = dev_set()
    files = cells(questions, expected_answers(keys))
    clean = files[Profile.CLEAN]
    first = clean.records[0]
    outage = record(Profile.CLEAN, first.key, RunOutcome.INFRASTRUCTURE_ERROR, record_id="outage")
    again = first.model_copy(update={"replaces": "outage"})
    files[Profile.CLEAN] = CellFiles(clean.manifest, (outage, again, *clean.records[1:]))
    study = graded(questions, keys, files)
    assert all(study.scores().values())
    assert study.grading.unfinished == 0
    assert study.graded["outage"].grade.superseded_by == first.record_id


def test_runs_that_cannot_be_compared_are_refused() -> None:
    questions, keys = dev_set()
    sound = cells(questions, expected_answers(keys))
    assert cell_problems(sound) == []

    def changed(profile: Profile, **inputs: str) -> str:
        cell = sound[profile]
        new = cell.manifest.model_copy(update={"inputs": {**cell.manifest.inputs, **inputs}})
        return "\n".join(cell_problems({**sound, profile: CellFiles(new, cell.records)}))

    assert "clean and dirty ran with a different cases" in changed(Profile.DIRTY, cases="other")
    assert "clean and dirty ran with a different spec" in changed(Profile.DIRTY, spec="other")
    assert "legacy and enterprise ran with a different spec" in changed(
        Profile.ENTERPRISE, spec="other"
    )
    assert "clean and legacy ran with a different records" in changed(
        Profile.LEGACY, records="other"
    )
    assert "used another limits" in changed(Profile.CLEAN, limits="other")
    same = {
        p: CellFiles(
            f.manifest.model_copy(update={"inputs": {**f.manifest.inputs, "spec": "one"}}), ()
        )
        for p, f in sound.items()
    }
    assert "legacy and original have the same spec" in "\n".join(cell_problems(same))
    assert cell_problems({Profile.CLEAN: sound[Profile.CLEAN]}) == [
        "no runs for dirty, enterprise, legacy"
    ]
    for name in ("spec", "records"):
        unnamed = {
            p: CellFiles(
                f.manifest.model_copy(
                    update={"inputs": {k: v for k, v in f.manifest.inputs.items() if k != name}}
                ),
                f.records,
            )
            for p, f in sound.items()
        }
        assert f"clean: the manifest does not say which {name}" in cell_problems(unnamed)[0]
    clean = sound[Profile.CLEAN]
    twice = {**sound, Profile.LEGACY: CellFiles(sound[Profile.LEGACY].manifest, clean.records)}
    assert "is in two places" in "\n".join(cell_problems(twice))


def test_other_questions_or_keys_than_the_frozen_ones_are_refused() -> None:
    questions, keys = dev_set()
    files = cells(questions, expected_answers(keys))
    frozen = sealed_digest(questions, keys)
    assert grade_study("s", questions, keys, files, frozen_sha256=frozen)[1].frozen
    changed = [keys_for(keys[0].case_id, OTHER, OTHER), *keys[1:]]
    with pytest.raises(ValueError, match="the study froze"):
        grade_study("s", questions, changed, files, frozen_sha256=frozen)
    reworded = questions.paired[0].case.model_copy(update={"question": "Other?"})
    first = questions.paired[0].model_copy(update={"case": reworded})
    other = paired_set([first, *questions.paired[1:]])
    with pytest.raises(ValueError, match="different version of the questions"):
        grade_study("s", other, keys, files)


def test_a_replayed_question_may_gain_or_lose_its_answer() -> None:
    questions, _ = whole_set({Stratum.ROUTINE: 1})
    cases = [p.case for p in questions]
    cases[0] = cases[0].model_copy(update={"category": Category.UNANSWERABLE})
    asked = replay_set(cases)
    keys = [keys_for(cases[0].id, MISSING, RIGHT), keys_for(cases[1].id, RIGHT, MISSING)]
    study = graded(asked, keys, cells(asked, expected_answers(keys)))
    assert all(study.scores().values())


def grade(home: Path, public: Path, private: Path, *options: str) -> int:
    files = ["--cases", str(public), "--keys", str(private), "--home", str(home)]
    return main(["grade", "s", *files, *options])


def test_a_sealed_study_needs_its_freeze_and_every_attempt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    questions, keys = whole_set(dict.fromkeys(Stratum, 1), Split.SCORED)
    asked = paired_set(questions)
    right = expected_answers(keys)
    files = cells(
        asked,
        lambda p, s, m, case_id, n: (
            None if (p, case_id) == (Profile.DIRTY, "both-0-focal") else right(p, s, m, case_id, n)
        ),
    )
    write_study(tmp_path, "s", files, {})
    public, private = write_set(tmp_path, questions, keys)
    assert grade(tmp_path, public, private) == 1
    assert "needs its freeze.json" in capsys.readouterr().err
    directory = study_directory("s", tmp_path)
    freeze = {
        "paired_sha256": asked.digest,
        "sealed_sha256": sealed_digest(asked, keys),
        "analysis_plan_sha256": "x",
        "commit": "ignored here",
    }
    (directory / "freeze.json").write_text(json.dumps(freeze), "utf-8")
    assert grade(tmp_path, public, private) == 1
    assert "2 attempts have not run yet" in capsys.readouterr().err
    assert not (directory / "grades.jsonl").exists()
    assert grade(tmp_path, public, private, "--unfinished") == 0
    assert grade(tmp_path, public, private, "--unfinished", "--verify") == 0
    text = (directory / "grades.jsonl").read_text("utf-8")
    (directory / "grades.jsonl").write_text(text.replace("true", "false", 1), "utf-8")
    assert grade(tmp_path, public, private, "--unfinished", "--verify") == 1


def test_grades_say_what_kind_of_answer_was_right_but_not_the_answer() -> None:
    questions, keys = dev_set()
    secret = 987654321
    keys = [keys_for(keys[0].case_id, Answered(value=secret), Answered(value=secret)), *keys[1:]]
    rows, _ = grade_study("s", questions, keys, cells(questions, lambda *_: RIGHT))
    assert str(secret) not in "".join(row.model_dump_json() for row in rows)


def loaded(*modules: str) -> set[str]:
    names = ", ".join(f"rest_gauntlet.legacy.{module}" for module in modules)
    code = f"import sys, {names}; print('\\n'.join(sys.modules))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, check=True, text=True)
    return {n for n in done.stdout.split() if n.startswith("rest_gauntlet.")}


def test_the_grader_never_loads_the_facade_or_the_legacy_contract() -> None:
    """A mistake in a mapping must not be able to hide itself in the grades."""
    found = loaded("grading", "case_checks")
    for name in ("facade", "contract", "interface"):
        assert f"rest_gauntlet.legacy.{name}" not in found


def test_loading_questions_or_making_the_report_never_loads_key_code() -> None:
    found = loaded("analysis.questions", "report")
    assert "rest_gauntlet.legacy.analysis.answers" not in found
    assert "rest_gauntlet.legacy.grading" not in found
