"""How precisely the sealed design can measure the primary result, by simulation.

`uv run python -m rest_gauntlet.legacy.analysis.precision` prints the table in
docs/legacy-analysis-plan.md. Everything is assumed, and nothing comes from a model run.

A question either suffers from the changes or does not. One that suffers is passed `CAUGHT` of the
time on Enterprise, and every other one `USUAL` of the time. Only the 32 focal questions outside
the routine stratum can suffer. Which ones do differs between studies, as it would if the
scenarios had been written again.
"""

import random
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from statistics import fmean

from rest_gauntlet.contracts import AnswerKind, Case, Category, ScalarSpec, Split

from ..cases import Role, Stratum
from .estimates import CLEAN, COMBINED, ENTERPRISE, Attempt, measure
from .questions import Question

STUDIES = 400
SEED = 1
USUAL, CAUGHT = 0.97, 0.10
MODELS = ("weaker", "stronger")
SHARES = ((0.0, 0.0), (0.15, 0.05), (0.3, 0.15), (0.5, 0.25))
"""The chance that such a question catches each model."""


def _questions() -> list[Question]:
    found = []
    for stratum in Stratum:
        for number in range(8):
            for role in Role:
                name = f"{stratum}-{number}-{role}"
                case = Case(
                    id=name,
                    split=Split.SCORED,
                    category=Category.LOOKUP,
                    template_id=name,
                    question="?",
                    answer_format=ScalarSpec(kind=AnswerKind.INTEGER),
                )
                pair = f"{stratum}-{number}"
                found.append(Question(case, pair, pair, stratum, role))
    return found


def simulate(share: tuple[float, float], studies: int = STUDIES) -> dict[str, float]:
    """Points, except for the shares of studies."""
    rng, questions = random.Random(SEED), _questions()
    can_suffer = {q.case.id for q in questions if q.role is Role.FOCAL and q.stratum != "routine"}
    truth = -fmean(share) * (USUAL - CAUGHT) * len(can_suffer) / len(questions)
    estimates, widths, covered, excluded = [], [], 0, 0
    for _ in range(studies):
        scores: dict[Attempt, bool | None] = {}
        for q in questions:
            name = q.case.id
            # One draw for both models, so the stronger one is caught only where the weaker one is.
            luck = rng.random()
            for model, chance in zip(MODELS, share, strict=True):
                caught = name in can_suffer and luck < chance
                for number in (1, 2, 3):
                    scores[Attempt(CLEAN, model, name, number)] = rng.random() < USUAL
                    scores[Attempt(ENTERPRISE, model, name, number)] = rng.random() < (
                        CAUGHT if caught else USUAL
                    )
        found = measure(scores, questions, [COMBINED], MODELS, (CLEAN, ENTERPRISE))
        assert found is not None
        estimate = found.find(COMBINED)
        assert estimate.interval is not None
        low, high = estimate.interval
        estimates.append(estimate.difference)
        widths.append(high - low)
        covered += low <= truth <= high
        excluded += high < 0 or low > 0
    spread = sorted(float(e) for e in estimates)
    return {
        "truth": truth * 100,
        "mean": float(sum(estimates, Fraction(0)) / studies) * 100,
        "low": spread[round(studies * 0.025)] * 100,
        "high": spread[round(studies * 0.975) - 1] * 100,
        "half_width": fmean(widths) * 50,
        "covered": covered / studies,
        "excluded": excluded / studies,
    }


def main() -> None:
    print("weaker / stronger  true  95% of studies  half-width  covered  leaves out zero")
    with ProcessPoolExecutor(len(SHARES)) as pool:
        for share, r in zip(SHARES, pool.map(simulate, SHARES), strict=True):
            print(
                f"{share[0]:6.0%} / {share[1]:<7.0%} {r['truth']:6.1f} "
                f"{r['low']:6.1f} to {r['high']:5.1f}  ±{r['half_width']:.1f}  "
                f"{r['covered']:10.0%} {r['excluded']:12.0%}"
            )


if __name__ == "__main__":
    main()
