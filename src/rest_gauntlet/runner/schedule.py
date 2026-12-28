"""The seeded, balanced run order."""

import random
from collections.abc import Sequence

from rest_gauntlet.contracts import RunKey, StrategyId


def _balanced_rows(size: int) -> list[list[int]]:
    """Each number appears once in every column. For an even size (a Williams design), each
    number also directly follows every other number equally often."""
    first = [(i // 2) if i % 2 == 0 else size - 1 - i // 2 for i in range(size)]
    return [[(value + shift) % size for value in first] for shift in range(size)]


def build_schedule(
    *,
    case_ids: Sequence[str],
    strategies: Sequence[StrategyId],
    models: Sequence[str],
    attempts: int,
    seed: int,
) -> tuple[RunKey, ...]:
    """All first attempts, then all second attempts, and so on.

    Within an attempt, each case is a block holding every strategy and model once. Blocks step
    through the balanced rows, so within a model no strategy tends to run earlier, or after a
    particular other strategy. Models take turns, which spreads each provider's load.
    """
    for name, values in (("case", case_ids), ("strategy", strategies), ("model", models)):
        if not values or len(set(values)) != len(values):
            raise ValueError(f"{name} list must be non-empty and unique")
    rng = random.Random(seed)
    rows = _balanced_rows(len(strategies))
    order = {model: rng.sample(strategies, len(strategies)) for model in models}
    offset = {model: rng.randrange(len(rows)) for model in models}
    schedule = []
    block = 0
    for attempt in range(1, attempts + 1):
        for case_id in rng.sample(case_ids, len(case_ids)):
            turns = rng.sample(models, len(models))
            for position in range(len(strategies)):
                for model in turns:
                    row = rows[(block + offset[model]) % len(rows)]
                    strategy = order[model][row[position]]
                    schedule.append(
                        RunKey(case_id=case_id, strategy=strategy, model=model, attempt=attempt)
                    )
            block += 1
    return tuple(schedule)
