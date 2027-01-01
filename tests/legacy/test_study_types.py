"""Profiles, directories, paired cases and keys."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from rest_gauntlet.contracts import (
    Answered,
    AnswerKind,
    Case,
    CaseKey,
    Category,
    ReferenceRequest,
    RunKey,
    ScalarSpec,
    Split,
    StrategyId,
    Unavailable,
    UnavailableReason,
)
from rest_gauntlet.evaluation.keys import key_problems
from rest_gauntlet.legacy.cases import (
    PairedCase,
    ProfileKeys,
    Role,
    Stratum,
    Transition,
    grader_case,
)
from rest_gauntlet.legacy.profiles import ApiContract, Profile, Records
from rest_gauntlet.legacy.study import StudyKey, cell_directory

CASE = Case(
    id="x1",
    split=Split.DEV,
    category=Category.LOOKUP,
    template_id="t1",
    question="When?",
    answer_format=ScalarSpec(kind=AnswerKind.DATE),
)
MISSING = Unavailable(reason=UnavailableReason.INFORMATION_UNAVAILABLE)


def paired(**changes: Any) -> PairedCase:
    values: dict[str, Any] = {
        "case": CASE,
        "pair_id": "p1",
        "role": Role.FOCAL,
        "stratum": Stratum.RECORDS,
        "group_id": "g1",
    }
    return PairedCase(**(values | changes))


def key(expected: Answered | Unavailable) -> CaseKey:
    route = (ReferenceRequest(path="/api/part/"),)
    return CaseKey(case_id="x1", expected=expected, sql="SELECT 1", reference_requests=route)


def keys(transition: Transition, *answers: Answered | Unavailable) -> ProfileKeys:
    return ProfileKeys(
        case_id="x1",
        transition=transition,
        keys=dict(zip(Profile, map(key, answers), strict=True)),
        evidence="because",
    )


def day(number: int) -> Answered:
    return Answered(value=f"2026-01-0{number}")


def test_every_pairing_of_contract_and_records_occurs_once() -> None:
    assert {(p.contract, p.records) for p in Profile} == {
        (contract, records) for contract in ApiContract for records in Records
    }


def test_each_profile_has_its_own_directory(tmp_path: Path) -> None:
    assert cell_directory("dev", Profile.DIRTY, tmp_path) == tmp_path / "studies/dev/dirty"
    run = RunKey(case_id="x1", strategy=StrategyId.E, model="m", attempt=1)
    assert str(StudyKey(study="dev", profile=Profile.DIRTY, run=run)) == "dev/dirty/x1/E/m/1"
    with pytest.raises(ValidationError):
        StudyKey(study="../scored", profile=Profile.DIRTY, run=run)


@pytest.mark.parametrize(
    ("transition", "answers"),
    [
        (Transition.STABLE, (day(1), day(1), day(1), day(1))),
        (Transition.VALUE, (day(1), day(1), day(2), day(2))),
        (Transition.STATUS, (day(1), day(1), MISSING, MISSING)),
    ],
)
def test_the_declared_transition_must_match_the_keys(
    transition: Transition, answers: tuple[Answered | Unavailable, ...]
) -> None:
    assert keys(transition, *answers).transition is transition
    for other in set(Transition) - {transition}:
        with pytest.raises(ValidationError, match="transition"):
            keys(other, *answers)


@pytest.mark.parametrize(
    "answers", [(day(1), day(2), day(1), day(1)), (day(1), day(1), MISSING, day(1))]
)
def test_an_interface_cannot_change_the_answer(answers: tuple[Answered | Unavailable, ...]) -> None:
    with pytest.raises(ValidationError, match="same records"):
        keys(Transition.STABLE, *answers)


def test_the_grader_copy_passes_part_1s_checks_with_the_same_prompt() -> None:
    private = keys(Transition.STATUS, day(1), day(1), MISSING, MISSING)
    for profile_key in private.keys.values():
        copy = grader_case(paired(), profile_key)
        assert key_problems([copy], [profile_key]) == []
        assert copy.prompt() == CASE.prompt()
    assert key_problems([CASE], [private.keys[Profile.DIRTY]]) != []


def test_the_public_file_cannot_say_that_a_question_is_unanswerable() -> None:
    with pytest.raises(ValidationError, match="category"):
        paired(case=CASE.model_copy(update={"category": Category.UNANSWERABLE}))
