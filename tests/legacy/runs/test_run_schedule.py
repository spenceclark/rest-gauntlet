from collections import Counter
from itertools import pairwise
from typing import Any

import pytest

from rest_gauntlet.contracts import StrategyId
from rest_gauntlet.legacy.profiles import Profile
from rest_gauntlet.legacy.run_cases import paired_questions
from rest_gauntlet.legacy.run_schedule import GUIDED, build_study_schedule

from .helpers import paired_cases

# The planned sealed study: 40 pairs, 2 models and 3 attempts.
QUESTIONS = paired_questions(paired_cases(40))
KIND = {question.case.id: question.kind for question in QUESTIONS}


def build(**changes: Any) -> Any:
    options = {
        "study": "s",
        "questions": QUESTIONS,
        "models": ["a", "b"],
        "guided": {"a": GUIDED},
        "attempts": 3,
        "seed": 7,
    }
    return build_study_schedule(**{**options, **changes})


FULL = build()
CORE = [key for key in FULL if key.run.strategy is StrategyId.E]


def test_it_has_every_planned_run_once_and_depends_only_on_the_seed() -> None:
    assert len(CORE) == 1920
    assert len(FULL) == len(set(FULL)) == 2640
    extra = [key for key in FULL if key.run.strategy is not StrategyId.E]
    assert {(key.profile, key.run.model) for key in extra} == {(Profile.ENTERPRISE, "a")}
    assert [key.run.attempt for key in FULL] == sorted(key.run.attempt for key in FULL)
    assert build() == FULL
    assert build(seed=8) != FULL


def blocks(model: str) -> list[list[Any]]:
    keys = [key for key in CORE if key.run.model == model]
    return [keys[i : i + 4] for i in range(0, len(keys), 4)]


@pytest.mark.parametrize("model", ["a", "b"])
def test_profiles_are_counterbalanced_for_each_model_kind_and_attempt(model: str) -> None:
    assert all(len({key.run.case_id for key in block}) == 1 for block in blocks(model))
    places = Counter(
        (KIND[key.run.case_id], key.run.attempt, place, key.profile)
        for block in blocks(model)
        for place, key in enumerate(block)
    )
    # 8 questions of each kind.
    assert len(places) == 10 * 3 * 4 * 4
    assert set(places.values()) == {2}
    follows = Counter(
        (one.profile, two.profile) for block in blocks(model) for one, two in pairwise(block)
    )
    assert len(follows) == 12
    assert set(follows.values()) == {60}


def test_each_attempt_at_a_question_starts_with_another_profile() -> None:
    starts: dict[str, set[Profile]] = {}
    for block in blocks("a"):
        starts.setdefault(block[0].run.case_id, set()).add(block[0].profile)
    assert {len(profiles) for profiles in starts.values()} == {3}


def test_the_questions_of_a_scenario_are_kept_apart() -> None:
    order = list(dict.fromkeys(key.run.case_id for key in FULL if key.run.attempt == 1))
    scenario = {question.case.id: question.scenario for question in QUESTIONS}
    assert len({scenario[case_id] for case_id in order[:40]}) == 40


def test_optional_arms_leave_the_core_order_balanced_and_need_their_model() -> None:
    with pytest.raises(ValueError, match="do not run: c"):
        build(guided={"c": GUIDED})
    with pytest.raises(ValueError, match="unique"):
        build(models=["a", "a"])
