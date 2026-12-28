"""How often the bootstrap interval contains the truth, on made-up runs.

Run with `uv run python scripts/check_intervals.py`. It takes about half a minute.
Two strategies are equally good on average, but each question's difficulty varies, and some
questions favour one of them. The true difference is zero, so a 95% interval should contain
zero about 95% of the time.
"""

import random
from fractions import Fraction

from rest_gauntlet.analysis.bootstrap import paired_interval

QUESTIONS, ATTEMPTS, SIMULATIONS = 40, 3, 10_000


def contains_zero(differences: list[Fraction]) -> bool:
    found = paired_interval(differences)
    assert found is not None
    return found.low <= 0 <= found.high


def main() -> None:
    rng = random.Random(608)
    nested = independent = 0
    for _ in range(SIMULATIONS):
        by_question, by_attempt = [], []
        for _ in range(QUESTIONS):
            # Swapping the two chances at random keeps the true difference at exactly zero.
            chances = [rng.betavariate(0.8, 0.8)]
            chances.append(min(1.0, max(0.0, chances[0] + rng.choice([-0.4, 0, 0, 0.4]))))
            rng.shuffle(chances)
            pairs = [
                Fraction(int(rng.random() < chances[1]) - int(rng.random() < chances[0]))
                for _ in range(ATTEMPTS)
            ]
            by_attempt += pairs
            by_question.append(sum(pairs, Fraction(0)) / ATTEMPTS)
        nested += contains_zero(by_question)
        independent += contains_zero(by_attempt)
    print(f"repeats nested in questions: {nested / SIMULATIONS:.1%}")
    print(f"attempts treated as independent: {independent / SIMULATIONS:.1%}")


if __name__ == "__main__":
    main()
