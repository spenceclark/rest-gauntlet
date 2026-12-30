"""Starts a schedule, or carries on with one that stopped."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from rest_gauntlet.analysis.measures import run_seconds
from rest_gauntlet.contracts import (
    ALLOWED_PATHS,
    Case,
    GatewayFactory,
    Limits,
    ModelConfig,
    ReducedSpec,
    RunRecord,
    Strategy,
    StrategyId,
)
from rest_gauntlet.runner import (
    BenchmarkRunLoop,
    Manifest,
    ModelFactory,
    PriceTable,
    RunStore,
    SpendLedger,
    StopReason,
    TokenPacer,
    build_schedule,
    execute,
)
from rest_gauntlet.runner.spend import append_jsonl

from .setup import WHOLE_SPEC_TOKENS, check_strategies, git, schedule_inputs

STOP_FILE = "stop"
_STOP_POLL_SECONDS = 1.0


@dataclass(frozen=True)
class Plan:
    """What to run. The same plan resumes a schedule, and a different one is refused."""

    cases: Sequence[Case]
    strategies: dict[StrategyId, Strategy]
    models: dict[str, ModelConfig]
    prices: PriceTable
    limits: Limits
    spec: ReducedSpec
    attempts: int
    seed: int
    concurrency: int
    tokens_a_minute: int | None = None
    """The provider's token limit, if requests must be spaced out to stay under it."""

    def manifest(self) -> Manifest:
        return Manifest(
            seed=self.seed,
            inputs=schedule_inputs(
                cases=self.cases,
                models=self.models.values(),
                prices=self.prices,
                limits=self.limits,
                spec=self.spec,
                concurrency=self.concurrency,
                tokens_a_minute=self.tokens_a_minute,
            ),
            schedule=build_schedule(
                case_ids=[case.id for case in self.cases],
                strategies=list(self.strategies),
                models=list(self.models),
                attempts=self.attempts,
                seed=self.seed,
            ),
        )


async def run_plan(
    plan: Plan,
    directory: Path,
    *,
    models: ModelFactory,
    gateways: GatewayFactory,
    ceiling: Decimal,
    replace_outages: bool = False,
    say: Callable[[str], None] = print,
) -> StopReason:
    """`ceiling` covers everything ever spent in this directory, and may change on resume."""
    manifest = plan.manifest()
    with RunStore.open(directory, manifest) as store:
        ledger = store.ledger(ceiling)
        waiting = len(store.outages()) if replace_outages else len(store.pending())
        say(
            f"{waiting} runs to do, {len(manifest.schedule)} in the schedule. "
            f"Spent so far ${ledger.total:.4f}, ceiling ${ceiling}"
        )
        if not waiting:
            return StopReason.FINISHED
        await check_strategies(plan.strategies.values(), gateways, plan.spec)
        # One line for each start, since a pilot may be stopped and carried on many times.
        log = directory / "starts.jsonl"
        start = {
            "started_at": datetime.now(UTC).isoformat(),
            "commit": git("rev-parse", "HEAD").strip(),
            "uncommitted_changes": bool(git("status", "--porcelain").strip()),
            "ceiling": str(ceiling),
            "replace_outages": replace_outages,
        }
        append_jsonl(log, {"event": "started", **start})
        loop = BenchmarkRunLoop(
            models=models,
            gateways=gateways,
            spec=plan.spec,
            limits=plan.limits,
            prices=plan.prices,
            ledger=ledger,
            pacer=TokenPacer(plan.tokens_a_minute) if plan.tokens_a_minute else None,
            spec_tokens=WHOLE_SPEC_TOKENS
            if len(plan.spec.operations) > len(ALLOWED_PATHS)
            else None,
        )
        async with _stop_file(directory / STOP_FILE) as stop:
            reason = await execute(
                store,
                loop,
                cases={case.id: case for case in plan.cases},
                strategies=plan.strategies,
                models=plan.models,
                concurrency=plan.concurrency,
                ledger=ledger,
                stop=stop,
                replace_outages=replace_outages,
                on_record=_progress(waiting, ledger, say),
            )
        append_jsonl(
            log,
            {
                "event": "stopped",
                "stopped_at": datetime.now(UTC).isoformat(),
                "reason": reason,
                "spent": str(ledger.total),
            },
        )
        say(
            f"stopped: {reason}. {len(store.pending())} runs without a record, "
            f"{len(store.outages())} outages to replace. Spent ${ledger.total:.4f}"
        )
        return reason


def _progress(
    waiting: int, ledger: SpendLedger, say: Callable[[str], None]
) -> Callable[[RunRecord], None]:
    done = 0

    def show(record: RunRecord) -> None:
        nonlocal done
        done += 1
        key = record.key
        seconds = run_seconds(record)
        ending = f"{record.outcome} ({record.exhausted_limit or record.error or 'ok'})"
        say(
            f"{done}/{waiting} {key.case_id} {key.strategy} {key.model} #{key.attempt}: "
            f"{ending[:160]}, {seconds:.0f} s, ${ledger.total:.4f} in total"
        )

    return show


@asynccontextmanager
async def _stop_file(path: Path) -> AsyncIterator[asyncio.Event]:
    """Sets the event once the file appears.

    A file also reaches a schedule in the background. Ctrl+C would not do for a gentle stop: on
    Windows it reaches strategy F's Worker processes too, and spoils the runs in progress.
    """
    path.unlink(missing_ok=True)  # noqa: ASYNC240
    stop = asyncio.Event()

    async def watch() -> None:
        while not path.exists():  # noqa: ASYNC110, ASYNC240
            await asyncio.sleep(_STOP_POLL_SECONDS)
        stop.set()

    task = asyncio.create_task(watch())
    try:
        yield stop
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        path.unlink(missing_ok=True)  # noqa: ASYNC240
