"""The seeded order of a study, with the profiles interleaved and counterbalanced."""

import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from itertools import zip_longest
from typing import NamedTuple

from rest_gauntlet.contracts import RunKey, StrategyId
from rest_gauntlet.runner.schedule import _balanced_rows

from .profiles import Profile
from .run_cases import Question
from .study import StudyKey, StudyName

CORE = StrategyId.E
"""Runs in all four profiles, with every model."""
GUIDED = (StrategyId.B, StrategyId.C, StrategyId.D)
"""The optional arms. They run only on Enterprise, and only with the models given for them."""


class _Arm(NamedTuple):
    profile: Profile
    strategy: StrategyId


def build_study_schedule(
    *,
    study: StudyName,
    questions: Sequence[Question],
    models: Sequence[str],
    guided: Mapping[str, Sequence[StrategyId]],
    attempts: int,
    seed: int,
) -> tuple[StudyKey, ...]:
    """All first attempts, then all second attempts, and so on.

    Within an attempt each question is a block, in which models take turns. For each model:

    - Over every four questions of a kind, each profile comes once in each place and directly
      after each other profile once.
    - Each new attempt at a question starts with another profile, for up to four attempts.
    - Optional arms go in random places, and leave the order of the four profiles as it is.
    """
    ids = [question.case.id for question in questions]
    for name, values in (("question", ids), ("model", models)):
        if not values or len(set(values)) != len(values):
            raise ValueError(f"{name} list must be non-empty and unique")
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    if unknown := set(guided) - set(models):
        raise ValueError(f"optional arms for models that do not run: {', '.join(sorted(unknown))}")
    rng = random.Random(seed)
    rows = _balanced_rows(len(Profile))
    order = {model: rng.sample(list(Profile), len(Profile)) for model in models}
    offset = {model: rng.randrange(len(rows)) for model in models}
    rank = _ranks(questions, rng)
    schedule = []
    for attempt in range(1, attempts + 1):
        for case_id in _interleaved(questions, rng):
            turns = rng.sample(models, len(models))
            lines = []
            for model in turns:
                row = rows[(rank[case_id] + offset[model] + attempt) % len(rows)]
                arms = [_Arm(order[model][place], CORE) for place in row]
                for strategy in guided.get(model, ()):
                    arm = _Arm(Profile.ENTERPRISE, strategy)
                    arms.insert(rng.randint(0, len(arms)), arm)
                lines.append([(model, arm) for arm in arms])
            for place in zip_longest(*lines):
                for model, arm in filter(None, place):
                    run = RunKey(
                        case_id=case_id, strategy=arm.strategy, model=model, attempt=attempt
                    )
                    schedule.append(StudyKey(study=study, profile=arm.profile, run=run))
    return tuple(schedule)


def _ranks(questions: Sequence[Question], rng: random.Random) -> dict[str, int]:
    """Numbers the questions kind by kind, in random order within a kind."""
    kinds: defaultdict[str, list[str]] = defaultdict(list)
    for question in questions:
        kinds[question.kind].append(question.case.id)
    ordered = [
        case_id for kind in sorted(kinds) for case_id in rng.sample(kinds[kind], k=len(kinds[kind]))
    ]
    return {case_id: number for number, case_id in enumerate(ordered)}


def _interleaved(questions: Sequence[Question], rng: random.Random) -> list[str]:
    """One question of every scenario in random order, then a second of each, and so on."""
    scenarios: defaultdict[str, list[str]] = defaultdict(list)
    for question in questions:
        scenarios[question.scenario].append(question.case.id)
    shuffled = [rng.sample(ids, len(ids)) for ids in scenarios.values()]
    found = []
    for layer in zip_longest(*shuffled):
        present = [case_id for case_id in layer if case_id]
        found += rng.sample(present, len(present))
    return found
