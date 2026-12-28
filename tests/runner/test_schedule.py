import asyncio
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import pytest

from rest_gauntlet.contracts import (
    Case,
    ModelConfig,
    RunKey,
    RunOutcome,
    RunRecord,
    Strategy,
    StrategyId,
    UsageRecord,
)
from rest_gauntlet.runner import (
    Manifest,
    RunStore,
    SpendCeilingReached,
    SpendLedger,
    StopReason,
    build_schedule,
    execute,
)
from rest_gauntlet.stubs import STUB_MODEL, StubStrategy

from .helpers import CASE

NOW = datetime(2026, 1, 1, tzinfo=UTC)
FULL = build_schedule(
    case_ids=[f"c{i}" for i in range(40)],
    strategies=list(StrategyId)[:6],
    models=["a", "b", "c", "d", "e"],
    attempts=3,
    seed=7,
)
SMALL = build_schedule(
    case_ids=["x", "y"], strategies=[StrategyId.A], models=["stub"], attempts=5, seed=1
)
CASES = {name: CASE.model_copy(update={"id": name}) for name in ("x", "y")}


def test_the_schedule_has_every_run_once_and_depends_only_on_the_seed() -> None:
    assert len(FULL) == len(set(FULL)) == 3600
    assert [key.attempt for key in FULL] == sorted(key.attempt for key in FULL)
    arguments = {
        "case_ids": ["x", "y", "z"],
        "strategies": list(StrategyId)[:6],
        "models": ["a", "b"],
        "attempts": 2,
    }
    first = build_schedule(**arguments, seed=1)  # type: ignore[arg-type]
    assert first == build_schedule(**arguments, seed=1)  # type: ignore[arg-type]
    assert first != build_schedule(**arguments, seed=2)  # type: ignore[arg-type]


def test_strategies_are_balanced_within_each_model() -> None:
    for model in "abcde":
        keys = [key for key in FULL if key.model == model]
        blocks = [keys[i : i + 6] for i in range(0, len(keys), 6)]
        assert all(len({k.case_id for k in b}) == 1 and len(b) == 6 for b in blocks)
        positions = Counter((i, key.strategy) for b in blocks for i, key in enumerate(b))
        assert set(positions.values()) == {20}
        follows = Counter((one.strategy, two.strategy) for b in blocks for one, two in pairwise(b))
        assert len(follows) == 30
        assert set(follows.values()) == {20}


def manifest(**inputs: str) -> Manifest:
    return Manifest(seed=1, inputs=inputs or {"limits": "1"}, schedule=SMALL)


class FakeLoop:
    def __init__(self, outcomes: dict[int, RunOutcome] | None = None, hang_at: int = 0) -> None:
        self.keys: list[RunKey] = []
        self.active = self.peak = 0
        self._outcomes = outcomes or {}
        self._hang_at = hang_at
        self.checked: list[str] = []
        self.hanging = asyncio.Event()

    def preflight(self, model: ModelConfig) -> None:
        self.checked.append(model.key)

    async def run(
        self, *, case: Case, strategy: Strategy, model: ModelConfig, attempt: int
    ) -> RunRecord:
        key = RunKey(case_id=case.id, strategy=strategy.id, model=model.key, attempt=attempt)
        self.keys.append(key)
        number = len(self.keys)
        if number == self._hang_at:
            self.hanging.set()
            await asyncio.sleep(60)
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.001)
        self.active -= 1
        return RunRecord(
            record_id=f"{id(self)}-{number}",
            key=key,
            started_at=NOW,
            finished_at=NOW,
            outcome=self._outcomes.get(number, RunOutcome.FORMAT_FAILURE),
            limits_sha256="x",
            spec_sha256="x",
        )


async def go(store: RunStore, loop: FakeLoop, **options: object) -> StopReason:
    return await execute(
        store,
        loop,
        cases=CASES,
        strategies={StrategyId.A: StubStrategy()},
        models={"stub": STUB_MODEL},
        **{"concurrency": 1, **options},  # type: ignore[arg-type]
    )


async def test_interrupted_schedule_resumes_without_repeats_or_losses(tmp_path: Path) -> None:
    # Cancelled during the fourth run, as when the process is stopped.
    first = FakeLoop(hang_at=4)
    with RunStore.open(tmp_path, manifest()) as store:
        task = asyncio.create_task(go(store, first))
        await first.hanging.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    # Then a crash part-way through writing a record.
    with (tmp_path / "records.jsonl").open("ab") as file:
        file.write(b'{"record_id": "torn')

    second = FakeLoop()
    with RunStore.open(tmp_path, manifest()) as store:
        assert await go(store, second) is StopReason.FINISHED
    assert second.keys == list(SMALL[3:])
    with RunStore.open(tmp_path, manifest()) as store:
        assert [record.key for record in store.records] == list(SMALL)
        assert store.pending() == []
        third = FakeLoop()
        await go(store, third)
        assert third.keys == []


async def test_concurrency_is_constant_and_capped(tmp_path: Path) -> None:
    loop = FakeLoop()
    with RunStore.open(tmp_path, manifest()) as store:
        await go(store, loop, concurrency=3)
        assert loop.peak == 3
        assert Counter(record.key for record in store.records) == Counter(SMALL)


async def test_outages_stop_the_schedule_and_are_replaced_only_on_request(tmp_path: Path) -> None:
    down = RunOutcome.INFRASTRUCTURE_ERROR
    with RunStore.open(tmp_path, manifest()) as store:
        reason = await go(store, FakeLoop({1: down, 3: down, 4: down}), max_failures_in_a_row=2)
        assert (reason, len(store.records)) == (StopReason.PROVIDER_FAILURES, 4)
        lost = [store.records[i] for i in (0, 2, 3)]
        await go(store, FakeLoop())
        assert len(store.records) == len(SMALL)

        assert await go(store, FakeLoop(), replace_outages=True) is StopReason.FINISHED
        added = store.records[len(SMALL) :]
        assert sorted((str(r.key), r.replaces) for r in added) == sorted(
            (str(r.key), r.record_id) for r in lost
        )
        assert store.outages() == []


async def test_one_failing_model_stops_the_schedule_despite_healthy_ones(tmp_path: Path) -> None:
    schedule = build_schedule(
        case_ids=["x"], strategies=[StrategyId.A], models=["bad", "good"], attempts=9, seed=1
    )

    class HalfDown(FakeLoop):
        async def run(
            self, *, case: Case, strategy: Strategy, model: ModelConfig, attempt: int
        ) -> RunRecord:
            record = await super().run(case=case, strategy=strategy, model=model, attempt=attempt)
            if model.key == "good":
                return record
            # A rejected request, such as a setting the provider does not accept.
            refused = UsageRecord(
                route="x", model_id="x", started_at=NOW, finished_at=NOW, error="HTTP 400"
            )
            return record.model_copy(
                update={"outcome": RunOutcome.MODEL_ERROR, "usage": (refused,)}
            )

    loop = HalfDown()
    models = {name: STUB_MODEL.model_copy(update={"key": name}) for name in ("bad", "good")}
    with RunStore.open(tmp_path, Manifest(seed=1, inputs={}, schedule=schedule)) as store:
        reason = await execute(
            store,
            loop,
            cases=CASES,
            strategies={StrategyId.A: StubStrategy()},
            models=models,
            concurrency=1,
        )
        assert reason is StopReason.PROVIDER_FAILURES
        assert sum(r.key.model == "bad" for r in store.records) == 5
    assert loop.checked == ["bad", "good"]


async def test_stop_request_lets_the_current_run_finish(tmp_path: Path) -> None:
    stop = asyncio.Event()
    stop.set()
    with RunStore.open(tmp_path, manifest()) as store:
        assert await go(store, FakeLoop(), stop=stop) is StopReason.REQUESTED
        assert store.records == []


async def test_a_reached_ceiling_stops_the_schedule(tmp_path: Path) -> None:
    with RunStore.open(tmp_path, manifest()) as store:
        ledger = store.ledger(Decimal(1))
        with pytest.raises(SpendCeilingReached):
            ledger.reserve("r", Decimal(2))
        assert await go(store, FakeLoop(), ledger=ledger) is StopReason.SPEND_CEILING
        assert len(store.records) == 1


def test_resume_refuses_changed_inputs(tmp_path: Path) -> None:
    with RunStore.open(tmp_path, manifest(limits="1", prices="1")):
        pass
    with (
        pytest.raises(ValueError, match="changed: prices"),
        RunStore.open(tmp_path, manifest(limits="1", prices="2")),
    ):
        pass


def test_a_directory_cannot_be_opened_twice(tmp_path: Path) -> None:
    # The lock belongs to the open file, so this is the same as a second process.
    with (
        RunStore.open(tmp_path, manifest()),
        pytest.raises(RuntimeError, match="in use"),
        RunStore.open(tmp_path, manifest()),
    ):
        pass
    with RunStore.open(tmp_path, manifest()):
        pass


def test_ledger_counts_reservations_across_a_crash(tmp_path: Path) -> None:
    journal = tmp_path / "spend.jsonl"
    ledger = SpendLedger(Decimal(10), journal)
    settled = ledger.reserve("one", Decimal(4))
    ledger.settle(settled, Decimal("0.5"), "provider")
    ledger.settle(ledger.reserve("two", Decimal(1)), None, "estimated")
    ledger.reserve("three", Decimal(2))  # Never settled.
    with journal.open("ab") as file:
        file.write(b'{"request": "to')

    again = SpendLedger(Decimal(10), journal)
    assert again.total == ledger.total == Decimal("3.5")
    again.reserve("four", Decimal("6.5"))
    with pytest.raises(SpendCeilingReached):
        again.reserve("five", Decimal("0.01"))
