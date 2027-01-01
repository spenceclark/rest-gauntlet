"""`check-cases` accepts a sound set, and names each fault in a broken one."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from analysis.synthetic import LIMITS

from rest_gauntlet.contracts import Answered, ReferenceRequest, Split
from rest_gauntlet.legacy.__main__ import main
from rest_gauntlet.legacy.analysis.questions import load_questions, paired_set, replay_set
from rest_gauntlet.legacy.case_checks import check
from rest_gauntlet.legacy.cases import PairedCase, ProfileKeys, Role, Stratum
from rest_gauntlet.legacy.profiles import Profile

from .made_up import DEV_SIZES, MISSING, RIGHT, WRONG, keys_for, paired, whole_set, write_set

SEALED_SIZES = dict.fromkeys(Stratum, 8)


def problems(questions: list[PairedCase], keys: list[ProfileKeys]) -> str:
    return "\n".join(check(paired_set(questions), keys, LIMITS).problems)


@pytest.mark.parametrize(("sizes", "split"), [(DEV_SIZES, Split.DEV), (SEALED_SIZES, Split.SCORED)])
def test_a_sound_set_passes(sizes: dict[Stratum, int], split: Split) -> None:
    questions, keys = whole_set(sizes, split)
    found = check(paired_set(questions), keys, LIMITS)
    assert found.problems == ()
    assert all("should have a question with an answer" in w for w in found.warnings)


def test_a_sealed_set_marked_as_development_is_refused() -> None:
    """It would get past the runner's guard, which asks for a freeze by split."""
    questions, keys = whole_set(SEALED_SIZES, Split.DEV)
    (problem,) = check(paired_set(questions), keys, LIMITS).problems
    assert "needs `split: scored`" in problem


def change(name: str, **fields: Any) -> Callable[[list[PairedCase]], None]:
    def apply(questions: list[PairedCase]) -> None:
        at = next(i for i, p in enumerate(questions) if p.case.id == name)
        in_case = {k: v for k, v in fields.items() if k in ("template_id", "split", "question")}
        rest = {k: v for k, v in fields.items() if k not in in_case}
        case = questions[at].case.model_copy(update=in_case)
        questions[at] = questions[at].model_copy(update={"case": case, **rest})

    return apply


@pytest.mark.parametrize(
    ("apply", "message"),
    [
        (change("both-0-control", role=Role.FOCAL), "needs one focal question and one control"),
        (change("both-0-control", stratum=Stratum.RECORDS), "the same stratum and group"),
        (change("both-0-focal", group_id="records-0"), "is in more than one stratum"),
        (change("both-0-focal", template_id="both-1"), "is in more than one group"),
        (change("both-0-focal", split=Split.SCORED), "exactly one split"),
        (change("both-0-focal", exposures=()), "name the changes"),
        (change("routine-0-focal", exposures=("x",)), "must not meet a change"),
        (lambda questions: questions.pop(), "15 questions in 8 pairs, not 16 in 8"),
    ],
)
def test_each_fault_in_the_design_is_named(
    apply: Callable[[list[PairedCase]], None], message: str
) -> None:
    questions, keys = whole_set(DEV_SIZES)
    apply(questions)
    keys = [k for k in keys if k.case_id in {p.case.id for p in questions}]
    assert message in problems(questions, keys)


def test_every_stratum_and_kind_of_answer_is_needed() -> None:
    questions, keys = whole_set({Stratum.ROUTINE: 8})
    found = problems(questions, keys)
    for text in ("stratum both has no pair", "ambiguous_term", "ambiguous_identifier"):
        assert text in found
    assert "no answer is unavailable" in found
    questions, keys = whole_set(SEALED_SIZES | {Stratum.BOTH: 9, Stratum.RECORDS: 7}, Split.SCORED)
    assert "stratum both has 9 pairs, not 8" in problems(questions, keys)


def replaced(keys: list[ProfileKeys], new: ProfileKeys) -> list[ProfileKeys]:
    return [new if item.case_id == new.case_id else item for item in keys]


def test_faults_in_the_keys_are_named() -> None:
    questions, keys = whole_set(DEV_SIZES)
    name = "both-0-control"
    assert f"{name}: no keys" in problems(questions, [k for k in keys if k.case_id != name])
    assert "no such question" in problems(questions, [*keys, keys_for("x", RIGHT, RIGHT)])
    wrong_type = keys_for(name, Answered(value="one"), Answered(value="one"))
    assert "does not fit the format" in problems(questions, replaced(keys, wrong_type))
    outside = (ReferenceRequest(path="/api/user/"),)
    no_route = keys_for(name, RIGHT, RIGHT, reference_requests=outside)
    assert "enterprise: both-0-control: reference path is out of scope" in problems(
        questions, replaced(keys, no_route)
    )
    # Part 1 allows an abstention without one. Here it must show what was looked for.
    bare = keys_for("records-0-focal", RIGHT, MISSING, reference_requests=())
    assert "dirty: records-0-focal: needs the REST route" in problems(
        questions, replaced(keys, bare)
    )
    moved = keys_for("interface-0-focal", RIGHT, WRONG)
    assert "must use unchanged records" in problems(questions, replaced(keys, moved))


def test_the_same_records_need_the_same_tolerance() -> None:
    questions, keys = whole_set(DEV_SIZES)
    item = keys[0]
    loose = item.keys[Profile.LEGACY].model_copy(update={"tolerance": "0.1"})
    keys[0] = item.model_copy(update={"keys": {**item.keys, Profile.LEGACY: loose}})
    assert "clean and legacy have the same records but other tolerances" in problems(
        questions, keys
    )


def test_sets_may_not_share_anything() -> None:
    questions, keys = whole_set(DEV_SIZES)
    other = paired_set(
        [
            paired(
                "elsewhere",
                "both-0",
                Role.FOCAL,
                Stratum.BOTH,
                question="  made up NUMBER both-1-focal?",
            )
        ]
    )
    found = "\n".join(check(paired_set(questions), keys, LIMITS, [other]).problems)
    for what in ("template both-0", "group both-0", "pair both-0", "wording both-1-focal"):
        assert f"{what} is used in another set" in found


def test_words_that_depend_on_the_date_are_warned_about() -> None:
    questions, keys = whole_set(DEV_SIZES)
    change("both-0-focal", question="How many orders are overdue today?")(questions)
    change("both-1-focal", question="What is enterprise stock?")(questions)
    late = (ReferenceRequest(path="/api/part/", query={"overdue": True}),)
    keys = replaced(keys, keys_for("both-0-control", RIGHT, RIGHT, reference_requests=late))
    keys = replaced(keys, keys_for("both-1-control", RIGHT, RIGHT, sql="select CURRENT_DATE"))
    found = check(paired_set(questions), keys, LIMITS)
    assert found.problems == ()
    text = "\n".join(found.warnings)
    assert "both-0-focal: the question may depend on the date: 'overdue'" in text
    assert "both-1-focal: the question has the name of a profile" in text
    assert "dirty: both-0-control: the route may depend on the date" in text
    assert "clean: both-1-control: the SQL may depend on the date" in text


def test_a_replay_needs_keys_but_no_pairs() -> None:
    questions, keys = whole_set(DEV_SIZES)
    cases = [p.case for p in questions]
    assert check(replay_set(cases), keys, LIMITS).problems == ()
    assert "no keys" in "\n".join(check(replay_set(cases), keys[1:], LIMITS).problems)


def test_part_1s_question_files_load_as_a_replay() -> None:
    found = load_questions(Path(__file__).parents[3] / "cases/dev/cases.yaml")
    assert found.replay
    assert len(found.questions) == 10


def test_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    questions, keys = whole_set(DEV_SIZES)
    public, private = write_set(tmp_path, questions, keys)
    options = ["check-cases", "--cases", str(public), "--keys", str(private)]
    assert main(options) == 0
    first = capsys.readouterr().out
    assert "questions and keys sha256" in first
    assert "1 stable" not in first
    assert main([*options, "--other", str(public)]) == 1
    assert "is used in another set" in capsys.readouterr().err
    # The order in the key file does not matter.
    write_set(tmp_path, questions, keys[::-1])
    assert main(options) == 0
    assert capsys.readouterr().out == first
