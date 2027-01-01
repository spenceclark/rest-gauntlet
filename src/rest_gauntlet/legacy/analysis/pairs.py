"""Attempts compared one by one: flips between profiles, and one model against the other."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .estimates import Attempt, Condition, Scores
from .questions import Question

REPEATED = 2
"""Paired attempts at one question that must agree before a gain or a loss counts as repeatable."""


@dataclass(frozen=True)
class Flips:
    """Attempts with a score on both sides, paired by model, question and attempt number."""

    before: Condition
    after: Condition
    model: str
    kept: int
    lost: int
    """Passed before and failed after."""
    gained: int
    failed: int

    @property
    def paired(self) -> int:
        return self.kept + self.lost + self.gained + self.failed


def flips(scores: Scores, before: Condition, after: Condition, model: str) -> Flips:
    counts: Counter[tuple[bool, bool]] = Counter()
    for attempt, first in scores.items():
        if attempt.condition == before and attempt.model == model and first is not None:
            second = scores.get(attempt._replace(condition=after))
            if second is not None:
                counts[first, second] += 1
    return Flips(
        before,
        after,
        model,
        kept=counts[True, True],
        lost=counts[True, False],
        gained=counts[False, True],
        failed=counts[False, False],
    )


@dataclass(frozen=True)
class Passes:
    """How often one model passed one question in one profile."""

    passed: int
    scored: int

    def __str__(self) -> str:
        return f"{self.passed}/{self.scored}"


def question_passes(scores: Scores) -> Mapping[tuple[str, str, Condition], Passes]:
    """By question, model and condition."""
    found: dict[tuple[str, str, Condition], list[bool]] = defaultdict(list)
    for attempt, score in scores.items():
        values = found[attempt.case_id, attempt.model, attempt.condition]
        if score is not None:
            values.append(score)
    return {key: Passes(sum(values), len(values)) for key, values in found.items()}


@dataclass(frozen=True)
class TwoModels:
    """The same attempts by two models in one profile. For the routing study that follows."""

    first: str
    second: str
    both: int
    first_only: int
    second_only: int
    neither: int
    scenarios: int
    gains: tuple[str, ...] | None
    """Scenarios where the second model alone passed a question REPEATED times or more. None if no
    question has that many paired attempts."""
    losses: tuple[str, ...] | None

    @property
    def paired(self) -> int:
        return self.both + self.first_only + self.second_only + self.neither


def compare_models(
    scores: Scores, questions: Iterable[Question], where: Condition, models: Sequence[str]
) -> TwoModels:
    """Paired by question and attempt number, as the schedule numbers them."""
    first, second = models
    by_question: dict[str, Counter[tuple[bool, bool]]] = defaultdict(Counter)
    for attempt, one in scores.items():
        if attempt.condition == where and attempt.model == first and one is not None:
            two = scores.get(Attempt(where, second, attempt.case_id, attempt.number))
            if two is not None:
                by_question[attempt.case_id][one, two] += 1
    total = sum(by_question.values(), Counter[tuple[bool, bool]]())
    pairs = {q.case.id: q.pair_id for q in questions}

    def repeated(result: tuple[bool, bool]) -> tuple[str, ...]:
        return tuple(sorted({pairs[i] for i, n in by_question.items() if n[result] >= REPEATED}))

    enough = any(counts.total() >= REPEATED for counts in by_question.values())
    return TwoModels(
        first,
        second,
        both=total[True, True],
        first_only=total[True, False],
        second_only=total[False, True],
        neither=total[False, False],
        scenarios=len({pairs[i] for i in by_question}),
        gains=repeated((False, True)) if enough else None,
        losses=repeated((True, False)) if enough else None,
    )
