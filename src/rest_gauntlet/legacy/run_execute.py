"""Runs a study across its four profiles, and resumes it after an interruption.

Part 1's `execute` works through one directory. This one works through four at once, in the order of
the study's schedule, with Part 1's run loop, records and rules on what counts as done.
"""

import asyncio
import os
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Protocol

from rest_gauntlet.analysis.measures import run_seconds
from rest_gauntlet.benchmark.run import STOP_FILE, _stop_file
from rest_gauntlet.benchmark.setup import ROOT, check_server, check_strategies, git
from rest_gauntlet.contracts import (
    Case,
    GatewayFactory,
    Limits,
    ModelConfig,
    RunKey,
    RunRecord,
    Strategy,
    StrategyId,
)
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.runner import (
    BenchmarkRunLoop,
    ModelFactory,
    RunStore,
    SpendLedger,
    TokenPacer,
)
from rest_gauntlet.runner.execute import CheckedRunLoop, _provider_failed
from rest_gauntlet.runner.spend import append_jsonl

from .facade import FacadeTrace, profile_gateways
from .fixture import COPIES, HOME
from .profiles import Profile
from .run_cases import sealed_cases
from .run_ledger import open_ledger, whole_lines
from .run_plan import Stage, StudyManifest, StudyPlan
from .study import StudyKey, StudyName, cell_directory, study_directory

MANIFEST = "study.json"
STARTS = "starts.jsonl"
TRACES = "traces.jsonl"
MAX_REPLACEMENTS = 3
"""For one attempt, as in Part 1. What is still an outage then is missing."""

type Sink = Callable[[FacadeTrace], None]
type Say = Callable[[str], None]


class StudyStop(StrEnum):
    FINISHED = "finished"
    REQUESTED = "requested"
    SPEND_CEILING = "spend_ceiling"
    PROVIDER_FAILURES = "provider_failures"
    FACADE_FAULT = "facade_fault"
    """A mistake in our own translation. Results with one may be unfair, so look before resuming."""


class RunTraces(Contract):
    """One line of a cell's `traces.jsonl`. Private, like the records."""

    record_id: str
    traces: tuple[FacadeTrace, ...]


class TraceBook:
    """Holds each run's traces until its record ID is known.

    A trace names its attempt only, which an outage shares with its replacement. One attempt never
    runs twice at the same time, so its traces can wait here.
    """

    def __init__(self) -> None:
        self._open: defaultdict[tuple[Profile, RunKey], list[FacadeTrace]] = defaultdict(list)

    def add(self, trace: FacadeTrace) -> None:
        self._open[trace.profile, trace.key].append(trace)

    def take(self, key: StudyKey, record_id: str) -> RunTraces:
        found = self._open.pop((key.profile, key.run), [])
        return RunTraces(record_id=record_id, traces=tuple(found))


class StudyStore:
    """The four directories of a study. Open with `StudyStore.open`, under the ledger's lock."""

    def __init__(
        self, directory: Path, manifest: StudyManifest, cells: dict[Profile, RunStore]
    ) -> None:
        self.directory = directory
        self.manifest = manifest
        self.cells = cells

    @classmethod
    @contextmanager
    def open(cls, manifest: StudyManifest, home: Path) -> Iterator[StudyStore]:
        """Creates the study, or resumes it if it was made from the same manifest."""
        directory = study_directory(manifest.study, home)
        save_manifest(directory, manifest)
        with ExitStack() as opened:
            yield cls(
                directory,
                manifest,
                {
                    profile: opened.enter_context(
                        RunStore.open(
                            cell_directory(manifest.study, profile, home), manifest.cell(profile)
                        )
                    )
                    for profile in Profile
                },
            )

    def append(self, key: StudyKey, record: RunRecord, traces: RunTraces) -> None:
        cell = self.cells[key.profile]
        # Traces first, so that no record is ever without them.
        append_jsonl(cell.directory / TRACES, traces.model_dump(mode="json"))
        cell.append(record)

    def pending(self) -> list[StudyKey]:
        """Scheduled runs with no record, in schedule order."""
        left = {profile: set(cell.pending()) for profile, cell in self.cells.items()}
        return [key for key in self.manifest.schedule if key.run in left[key.profile]]

    def outages(self) -> list[tuple[StudyKey, str]]:
        """Runs whose latest record is an outage that may still be replaced, with its ID."""
        found = {}
        for profile, cell in self.cells.items():
            replaced = Counter(r.key for r in cell.records if r.replaces is not None)
            for run, record_id in cell.outages():
                if replaced[run] < MAX_REPLACEMENTS:
                    found[profile, run] = record_id
        return [
            (key, found[key.profile, key.run])
            for key in self.manifest.schedule
            if (key.profile, key.run) in found
        ]


def save_manifest(directory: Path, manifest: StudyManifest) -> None:
    """Writes `study.json`, or raises ValueError if it is there and differs."""
    path = directory / MANIFEST
    if path.exists():
        saved = StudyManifest.model_validate_json(path.read_bytes())
        if changed := saved.changes(manifest):
            raise ValueError(f"cannot resume, these changed: {', '.join(changed)}")
        return
    directory.mkdir(parents=True, exist_ok=True)
    # Rename last, so a crash cannot leave half a manifest.
    partial_path = path.with_suffix(".partial")
    partial_path.write_text(manifest.model_dump_json(), encoding="utf-8")
    partial_path.replace(path)


async def execute_study(
    store: StudyStore,
    loops: Mapping[tuple[Profile, str], CheckedRunLoop],
    *,
    cases: Mapping[str, Case],
    strategies: Mapping[StrategyId, Strategy],
    models: Mapping[str, ModelConfig],
    concurrency: int,
    ledger: SpendLedger,
    book: TraceBook,
    stop: asyncio.Event | None = None,
    replace_outages: bool = False,
    max_failures_in_a_row: int = 5,
    on_record: Callable[[StudyKey, RunRecord], None] | None = None,
) -> StudyStop:
    """Part 1's rules, over four profiles. The first reason to stop holds for all of them."""
    work: list[tuple[StudyKey, str | None]]
    work = [*store.outages()] if replace_outages else [(key, None) for key in store.pending()]
    for profile, name in sorted({(key.profile, key.run.model) for key, _ in work}):
        loops[profile, name].preflight(models[name])
    queue = iter(work)
    reason = StudyStop.FINISHED
    streak: Counter[str] = Counter()

    async def worker() -> None:
        nonlocal reason
        while reason is StudyStop.FINISHED:
            if stop and stop.is_set():
                reason = StudyStop.REQUESTED
                return
            item = next(queue, None)
            if item is None:
                return
            key, replaces = item
            run = key.run
            record = await loops[key.profile, run.model].run(
                case=cases[run.case_id],
                strategy=strategies[run.strategy],
                model=models[run.model],
                attempt=run.attempt,
            )
            if record.key != run:
                raise ValueError(f"asked for {run} but got a record for {record.key}")
            record = record.model_copy(update={"replaces": replaces})
            traces = book.take(key, record.record_id)
            store.append(key, record, traces)
            if on_record:
                on_record(key, record)
            streak[run.model] = streak[run.model] + 1 if _provider_failed(record) else 0
            if any(trace.fault for trace in traces.traces):
                reason = StudyStop.FACADE_FAULT
            elif reason is not StudyStop.FINISHED:
                return
            elif ledger.reached:
                reason = StudyStop.SPEND_CEILING
            elif streak[run.model] >= max_failures_in_a_row:
                reason = StudyStop.PROVIDER_FAILURES

    async with asyncio.TaskGroup() as group:
        for _ in range(concurrency):
            group.create_task(worker())
    return reason


class Environment(Protocol):
    """The fixture side of a study. Tests give their own."""

    def verify(self) -> None:
        """Raises RuntimeError unless both copies hold exactly the recorded data."""
        ...

    def gateways(self, profile: Profile, limits: Limits, trace: Sink | None) -> GatewayFactory: ...


class FixtureCopies:
    """The two real fixture copies."""

    def verify(self) -> None:
        # In a process of its own, because it reads the database passwords.
        done = subprocess.run(
            [sys.executable, "-m", "rest_gauntlet.legacy", "verify"],
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            env=os.environ | {"PYTHONIOENCODING": "utf-8"},
        )
        if done.returncode:
            lines = (done.stdout + done.stderr).strip().splitlines()[-4:]
            raise RuntimeError("the fixture copies are not as recorded:\n" + "\n".join(lines))
        for copy in COPIES.values():
            check_server(copy.origin)

    def gateways(self, profile: Profile, limits: Limits, trace: Sink | None) -> GatewayFactory:
        return profile_gateways(profile, limits, trace=trace)


async def run_study(
    plan: StudyPlan,
    *,
    models: ModelFactory,
    environment: Environment,
    cap: Decimal,
    ceiling: Decimal | None = None,
    replace_outages: bool = False,
    home: Path = HOME,
    say: Say = print,
) -> StudyStop:
    """`cap` covers every study ever run in `home`. `ceiling` is for this study alone."""
    manifest = plan.manifest()
    cap = min(cap, _allowed(plan, manifest, home) or cap)
    with (
        open_ledger(plan.study, cap, home, ceiling) as ledger,
        StudyStore.open(manifest, home) as store,
    ):
        waiting = len(store.outages()) if replace_outages else len(store.pending())
        say(
            f"{waiting} runs to do, {len(manifest.schedule)} in the schedule. "
            f"All of Part 2 has spent ${ledger.total:.4f}, and must stop at ${ledger.ceiling:.2f}"
        )
        if not waiting:
            return StudyStop.FINISHED
        environment.verify()
        for profile in Profile:
            used = {key.run.strategy for key in manifest.schedule if key.profile is profile}
            await check_strategies(
                [plan.strategies[name] for name in sorted(used)],
                environment.gateways(profile, plan.limits, None),
                plan.specs[profile.contract],
            )
        log = partial(append_jsonl, store.directory / STARTS)
        log(
            {
                "event": "started",
                "started_at": datetime.now(UTC).isoformat(),
                "commit": git("rev-parse", "HEAD").strip(),
                "uncommitted_changes": bool(git("status", "--porcelain").strip()),
                "cap": str(ledger.ceiling),
                "spent_by_all_studies": str(ledger.total),
                "replace_outages": replace_outages,
            }
        )
        book = TraceBook()
        async with _stop_file(store.directory / STOP_FILE) as stop:
            reason = await execute_study(
                store,
                _loops(plan, models, environment, ledger, book),
                cases={question.case.id: question.case for question in plan.questions},
                strategies=plan.strategies,
                models=plan.models,
                concurrency=plan.options.concurrency,
                ledger=ledger,
                book=book,
                stop=stop,
                replace_outages=replace_outages,
                on_record=_progress(plan.stage, waiting, ledger, say),
            )
        end = {
            "event": "stopped",
            "stopped_at": datetime.now(UTC).isoformat(),
            "reason": reason,
            "spent_by_all_studies": str(ledger.total),
        }
        try:
            environment.verify()
        except RuntimeError as error:
            log({**end, "fixture": "changed"})
            raise RuntimeError(f"the study stopped ({reason}), and then {error}") from error
        log({**end, "fixture": "as recorded"})
        say(
            f"stopped: {reason}. {len(store.pending())} runs without a record, "
            f"{len(store.outages())} outages to replace. "
            f"All of Part 2 has spent ${ledger.total:.4f}"
        )
        return reason


def _allowed(plan: StudyPlan, manifest: StudyManifest, home: Path) -> Decimal | None:
    """Refuses sealed questions without their freeze. Returns the cap that a freeze fixed."""
    from .run_freeze import check_freeze, freeze_path  # It imports this module.

    # Decided by the questions, not by the command that was used.
    sealed = sealed_cases(question.case for question in plan.questions)
    if sealed or plan.stage is Stage.SEALED:
        return check_freeze(manifest, home).cap_usd
    if freeze_path(plan.study, home).exists():
        raise ValueError(f"{plan.study} is frozen, so only its sealed questions may run in it")
    return None


def _loops(
    plan: StudyPlan,
    models: ModelFactory,
    environment: Environment,
    ledger: SpendLedger,
    book: TraceBook,
) -> dict[tuple[Profile, str], CheckedRunLoop]:
    pacers = {name: TokenPacer(n) for name, n in plan.options.tokens_a_minute.items()}
    return {
        (profile, name): BenchmarkRunLoop(
            models=models,
            gateways=environment.gateways(profile, plan.limits, book.add),
            spec=plan.specs[profile.contract],
            limits=plan.limits,
            prices=plan.prices,
            ledger=ledger,
            # One for each model, and not for each profile.
            pacer=pacers.get(name),
        )
        for profile in Profile
        for name in plan.options.models
    }


def _progress(
    stage: Stage, waiting: int, ledger: SpendLedger, say: Say
) -> Callable[[StudyKey, RunRecord], None]:
    done = 0

    def show(key: StudyKey, record: RunRecord) -> None:
        nonlocal done
        done += 1
        ending, where = str(record.outcome), key.run.model
        if stage is not Stage.SEALED:
            # A sealed run must not show which question, profile or error this was.
            where = f"{key.profile} {key.run}"
            ending += f" ({record.exhausted_limit or record.error or 'ok'})"[:160]
        say(
            f"{done}/{waiting} {where}: {ending}, {run_seconds(record):.0f} s, "
            f"${ledger.total:.4f} in total"
        )

    return show


def load_manifest(study: StudyName, home: Path = HOME) -> StudyManifest:
    path = study_directory(study, home) / MANIFEST
    if not path.exists():
        raise LookupError(f"there is no study {study} in {home / 'studies'}")
    return StudyManifest.model_validate_json(path.read_bytes())


def read_cell(study: StudyName, profile: Profile, home: Path = HOME) -> list[RunRecord]:
    """Safe while the study is running, because it changes nothing."""
    return [
        RunRecord.model_validate(line)
        for line in whole_lines(cell_directory(study, profile, home) / "records.jsonl")
    ]


def read_traces(study: StudyName, profile: Profile, home: Path = HOME) -> dict[str, RunTraces]:
    """By record ID. Runs that were interrupted have none."""
    found = map(
        RunTraces.model_validate, whole_lines(cell_directory(study, profile, home) / TRACES)
    )
    return {item.record_id: item for item in found}


def latest(records: list[RunRecord]) -> dict[RunKey, RunRecord]:
    """The record that counts for each attempt."""
    return {record.key: record for record in records}


def request_stop(study: StudyName, home: Path = HOME) -> None:
    load_manifest(study, home)
    (study_directory(study, home) / STOP_FILE).touch()
