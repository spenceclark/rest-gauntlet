"""What one policy used: one model and strategy in one profile.

Cost, time and load are over the attempts that have a score, because those are what answering a
question takes. Replaced outages and interrupted runs are research spend, and are kept apart.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from statistics import fmean

from rest_gauntlet.analysis.data import Run
from rest_gauntlet.analysis.measures import (
    Cell,
    Total,
    build_cells,
    rejected,
    spend,
    spread,
    total_cost,
)
from rest_gauntlet.runner import uncached_equivalent

from .data import GradedStudy
from .estimates import Condition

_INPUT = (
    "uncached_input_tokens",
    "cache_read_tokens",
    "cache_write_5m_tokens",
    "cache_write_30m_tokens",
    "cache_write_1h_tokens",
)


@dataclass(frozen=True)
class Usage:
    condition: Condition
    model: str
    cell: Cell
    spend: Total[Decimal]
    uncached: Total[Decimal]
    """The same requests with every input token at the regular price."""
    estimated_requests: int
    """Model requests whose cost is an estimate, since the provider gave none."""
    cache_share: float | None
    """Cached input tokens over all input tokens, in requests that reported both."""

    @property
    def per_thousand(self) -> Decimal | None:
        """USD for 1,000 questions asked."""
        return self.spend.known / self.cell.scored * 1000 if self.cell.scored else None

    @property
    def uncached_per_thousand(self) -> Decimal | None:
        return self.uncached.known / self.cell.scored * 1000 if self.cell.scored else None

    @property
    def per_correct(self) -> Decimal | None:
        return self.spend.known / self.cell.passes if self.cell.passes else None

    def mean(self, load: str) -> float | None:
        """Of one field of Part 1's `Load`."""
        return fmean(getattr(x, load) for x in self.cell.loads) if self.cell.loads else None

    @property
    def seconds(self) -> tuple[float, float] | None:
        found = spread(load.run_seconds for load in self.cell.loads)
        return (found.median, found.p95) if found else None


def usages(study: GradedStudy) -> list[Usage]:
    found = []
    for profile, cell_study in study.cells.items():
        for cell in build_cells(cell_study):
            runs = [
                run
                for run in cell_study.runs
                if run.scored
                and (run.record.key.model, run.record.key.strategy) == (cell.model, cell.strategy)
            ]
            requests = [u for run in runs for u in run.record.usage if not rejected(u)]
            price = cell_study.prices[cell.model]
            found.append(
                Usage(
                    condition=Condition(profile, cell.strategy),
                    model=cell.model,
                    cell=cell,
                    spend=total_cost(requests, price, spend),
                    uncached=total_cost(requests, price, uncached_equivalent),
                    estimated_requests=sum(u.provider_cost is None for u in requests),
                    cache_share=_cache_share(runs),
                )
            )
    return found


def _cache_share(runs: Sequence[Run]) -> float | None:
    requests = [
        usage
        for run in runs
        for usage in run.record.usage
        if usage.uncached_input_tokens is not None and usage.cache_read_tokens is not None
    ]
    every = sum(getattr(usage, name) or 0 for usage in requests for name in _INPUT)
    return sum(u.cache_read_tokens or 0 for u in requests) / every if every else None


@dataclass(frozen=True)
class Reconciled:
    """The spend journal against the records."""

    scored: Decimal
    outages: Decimal
    """Recorded, but replaced or never scored."""
    interrupted: Decimal
    """In the journal only: runs cut off with their process."""
    journal: Decimal
    unexplained: Decimal
    """What the journal has for recorded runs beyond their own cost. Requests of unknown cost stand
    in the journal at their worst case, so this is above zero when there are any."""
    unknown_requests: int


def reconcile(study: GradedStudy) -> Reconciled:
    scored = outages = Decimal(0)
    unknown, recorded = 0, set()
    for cell_study in study.cells.values():
        for run in cell_study.runs:
            cost = total_cost(run.record.usage, cell_study.prices[run.record.key.model], spend)
            unknown += cost.of - cost.requests
            recorded.add(run.record.record_id)
            if run.scored:
                scored += cost.known
            else:
                outages += cost.known
    journal = sum(study.journal.values(), Decimal(0))
    interrupted = sum((usd for r, usd in study.journal.items() if r not in recorded), Decimal(0))
    return Reconciled(
        scored=scored,
        outages=outages,
        interrupted=interrupted,
        journal=journal,
        unexplained=journal - interrupted - scored - outages,
        unknown_requests=unknown,
    )
