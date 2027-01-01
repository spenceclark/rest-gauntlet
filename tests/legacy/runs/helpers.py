"""Made-up questions for the runner's tests. None of them is a benchmark question."""

from rest_gauntlet.contracts import AnswerKind, Case, Category, ScalarSpec, Split
from rest_gauntlet.legacy.cases import PairedCase, Role, Stratum


def paired_cases(pairs: int, split: Split = Split.DEV) -> tuple[PairedCase, ...]:
    """Pairs take the strata in turn."""
    strata = list(Stratum)
    return tuple(
        PairedCase(
            case=Case(
                id=f"pair-{number}-{role}",
                split=split,
                category=Category.LOOKUP,
                template_id=f"made-up-{number}",
                question=f"How many widgets are in made-up box {number} ({role})?",
                answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
            ),
            pair_id=f"pair-{number}",
            role=role,
            stratum=strata[number % len(strata)],
            group_id=f"group-{number}",
        )
        for number in range(pairs)
        for role in Role
    )
