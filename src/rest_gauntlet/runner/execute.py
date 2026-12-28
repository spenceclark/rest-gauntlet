"""Runs a schedule, and resumes it after an interruption.

One directory holds one schedule: `manifest.json` (the order and what it was built from),
`records.jsonl` (one RunRecord per finished run) and `spend.jsonl` (see spend.py).

A run counts as done once its record is written, whatever its outcome, so a wrong answer is
never run again. Runs in progress when the process died have no record and run again; their
spending stays in the journal. Outages are only run again when asked, as replacements.
"""

import asyncio
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import IO, Protocol

from pydantic import Field

from rest_gauntlet.contracts import (
    Case,
    ModelConfig,
    RunKey,
    RunLoop,
    RunOutcome,
    RunRecord,
    Strategy,
    StrategyId,
)
from rest_gauntlet.contracts._base import Contract

from .spend import SpendLedger, append_jsonl, read_jsonl


class Manifest(Contract):
    """`inputs` names the hash or value of everything that must not change on resume."""

    seed: int
    inputs: dict[str, str]
    schedule: tuple[RunKey, ...] = Field(min_length=1)


class StopReason(StrEnum):
    FINISHED = "finished"
    REQUESTED = "requested"
    SPEND_CEILING = "spend_ceiling"
    PROVIDER_FAILURES = "provider_failures"


class CheckedRunLoop(RunLoop, Protocol):
    def preflight(self, model: ModelConfig) -> None: ...


class RunStore:
    """Open with `RunStore.open`, which stops a second process from using the same directory."""

    def __init__(self, directory: Path, manifest: Manifest) -> None:
        self.directory = directory
        self.manifest = manifest
        self._records_path = directory / "records.jsonl"
        self.records: list[RunRecord] = []
        if self._records_path.exists():
            self.records = [RunRecord.model_validate(r) for r in read_jsonl(self._records_path)]

    @classmethod
    @contextmanager
    def open(cls, directory: Path, manifest: Manifest) -> Iterator[RunStore]:
        """Creates the directory, or resumes it if it was made from the same manifest."""
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "lock").open("a+b") as lock:
            _lock(lock, directory)
            path = directory / "manifest.json"
            if path.exists():
                _check_same(Manifest.model_validate_json(path.read_bytes()), manifest)
            else:
                # Rename last, so a crash cannot leave half a manifest.
                partial = path.with_suffix(".partial")
                partial.write_text(manifest.model_dump_json(), encoding="utf-8")
                partial.replace(path)
            yield cls(directory, manifest)

    def ledger(self, ceiling: Decimal) -> SpendLedger:
        return SpendLedger(ceiling, self.directory / "spend.jsonl")

    def append(self, record: RunRecord) -> None:
        append_jsonl(self._records_path, record.model_dump(mode="json"))
        self.records.append(record)

    def pending(self) -> list[RunKey]:
        """Scheduled runs with no record, in schedule order."""
        done = {record.key for record in self.records}
        return [key for key in self.manifest.schedule if key not in done]

    def outages(self) -> list[tuple[RunKey, str]]:
        """Runs whose latest record is an infrastructure error, with that record's ID."""
        latest = {record.key: record for record in self.records}
        return [
            (key, record.record_id)
            for key in self.manifest.schedule
            if (record := latest.get(key)) and record.outcome is RunOutcome.INFRASTRUCTURE_ERROR
        ]


async def execute(
    store: RunStore,
    loop: CheckedRunLoop,
    *,
    cases: Mapping[str, Case],
    strategies: Mapping[StrategyId, Strategy],
    models: Mapping[str, ModelConfig],
    concurrency: int,
    ledger: SpendLedger | None = None,
    stop: asyncio.Event | None = None,
    replace_outages: bool = False,
    max_failures_in_a_row: int = 5,
    on_record: Callable[[RunRecord], None] | None = None,
) -> StopReason:
    """Work through the schedule with a constant number of runs in progress.

    Setting `stop` lets runs in progress finish. With `replace_outages`, runs only the
    replacements for recorded outages, each linked to the record it replaces.

    Stops when any one model's provider fails or rejects several runs in a row, since a bad key
    or setting would otherwise use up that model's whole schedule.
    """
    work: Sequence[tuple[RunKey, str | None]]
    work = store.outages() if replace_outages else [(key, None) for key in store.pending()]
    for key, _ in work:
        if key.case_id not in cases or key.strategy not in strategies or key.model not in models:
            raise LookupError(f"nothing supplied to run {key}")
    for name in sorted({key.model for key, _ in work}):
        loop.preflight(models[name])
    queue = iter(work)
    reason = StopReason.FINISHED
    streak: Counter[str] = Counter()

    async def worker() -> None:
        nonlocal reason
        while reason is StopReason.FINISHED:
            if stop and stop.is_set():
                reason = StopReason.REQUESTED
                return
            item = next(queue, None)
            if item is None:
                return
            key, replaces = item
            record = await loop.run(
                case=cases[key.case_id],
                strategy=strategies[key.strategy],
                model=models[key.model],
                attempt=key.attempt,
            )
            if record.key != key:
                raise ValueError(f"asked for {key} but got a record for {record.key}")
            record = record.model_copy(update={"replaces": replaces})
            store.append(record)
            if on_record:
                on_record(record)
            streak[key.model] = streak[key.model] + 1 if _provider_failed(record) else 0
            if ledger and ledger.reached:
                reason = StopReason.SPEND_CEILING
            elif streak[key.model] >= max_failures_in_a_row:
                reason = StopReason.PROVIDER_FAILURES

    async with asyncio.TaskGroup() as group:
        for _ in range(concurrency):
            group.create_task(worker())
    return reason


def _provider_failed(record: RunRecord) -> bool:
    """An outage, or a run that ended because the provider refused its last request."""
    refused = bool(record.usage) and record.usage[-1].error is not None
    return record.outcome is RunOutcome.INFRASTRUCTURE_ERROR or (
        record.outcome is RunOutcome.MODEL_ERROR and refused
    )


def _check_same(saved: Manifest, wanted: Manifest) -> None:
    names = {
        name
        for name in saved.inputs.keys() | wanted.inputs.keys()
        if saved.inputs.get(name) != wanted.inputs.get(name)
    }
    names |= {
        name for name in ("seed", "schedule") if getattr(saved, name) != getattr(wanted, name)
    }
    if names:
        raise ValueError(f"cannot resume, these changed: {', '.join(sorted(names))}")


def _lock(file: IO[bytes], directory: Path) -> None:
    """Held until the file closes. The operating system releases it if the process dies."""
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise RuntimeError(f"{directory} is in use by another process") from None
