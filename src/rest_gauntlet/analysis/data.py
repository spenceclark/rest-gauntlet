"""Loads one study: its schedules, records, grades, public cases, models and prices.

Expected answers are never loaded. Correctness comes from the grades file.
"""

import json
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pydantic import Field

from rest_gauntlet.contracts import Case, ModelConfig, RunKey, RunRecord, StrategyId
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.evaluation.cases import check_used
from rest_gauntlet.evaluation.grading import Grade, Verdict
from rest_gauntlet.evaluation.regrade import read_records
from rest_gauntlet.runner import Manifest, Price, PriceTable


class ModelTable(Contract):
    """A TOML file of `[[model]]` entries, each a ModelConfig."""

    model: tuple[ModelConfig, ...] = Field(min_length=1)

    @classmethod
    def load(cls, path: Path) -> ModelTable:
        return cls.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class Run:
    """One stored execution with its grade."""

    record: RunRecord
    grade: Grade

    @property
    def current(self) -> bool:
        return self.grade.superseded_by is None

    @property
    def scored(self) -> bool:
        """Current, and not an outage. Outages say nothing about the model."""
        return self.current and self.grade.verdict is not Verdict.INFRASTRUCTURE_ERROR


@dataclass(frozen=True)
class Study:
    schedule: tuple[RunKey, ...]
    seeds: tuple[int, ...]
    runs: tuple[Run, ...]
    cases: Mapping[str, Case]
    models: Mapping[str, ModelConfig]
    prices: Mapping[str, Price]
    journal: Mapping[str, Decimal]
    """USD by record_id from the spend journals. Unsettled requests stand at their worst case."""
    labels: frozenset[str] = frozenset()
    """The hashes of the operation labels fixed before the runs. Older runs have none."""

    @property
    def model_keys(self) -> list[str]:
        """In the order of the models file."""
        used = {key.model for key in self.schedule}
        return [name for name in self.models if name in used]

    @property
    def strategies(self) -> list[StrategyId]:
        used = {key.strategy for key in self.schedule}
        return [strategy for strategy in StrategyId if strategy in used]

    @property
    def interrupted_spend(self) -> Decimal:
        """Spend of runs cut off with their process. They have no record, so no model either."""
        recorded = {run.record.record_id for run in self.runs}
        return sum((usd for run, usd in self.journal.items() if run not in recorded), Decimal(0))


def build_study(
    *,
    manifests: Sequence[Manifest],
    records: Sequence[RunRecord],
    grades: Sequence[Grade],
    cases: Sequence[Case],
    models: ModelTable,
    prices: PriceTable,
    journal: Mapping[str, Decimal] | None = None,
) -> Study:
    """Raises ValueError or LookupError if the inputs do not belong together."""
    for manifest in manifests:
        check_used(cases, manifest)
    schedule = tuple(key for manifest in manifests for key in manifest.schedule)
    _no_repeats("scheduled attempt", schedule)
    _no_repeats("record", [record.record_id for record in records])
    _no_repeats("grade", [grade.record_id for grade in grades])
    _no_repeats("case", [case.id for case in cases])
    _no_repeats("model", [model.key for model in models.model])
    cases_by_id = {case.id: case for case in cases}
    models_by_key = {model.key: model for model in models.model}
    if unknown := {key.case_id for key in schedule} - cases_by_id.keys():
        raise ValueError(f"no case for {', '.join(sorted(unknown))}")
    if unknown := {key.model for key in schedule} - models_by_key.keys():
        raise ValueError(f"no model settings for {', '.join(sorted(unknown))}")
    if len({cases_by_id[key.case_id].split for key in schedule}) > 1:
        raise ValueError("development and scored cases must not share a report")
    return Study(
        schedule=schedule,
        seeds=tuple(manifest.seed for manifest in manifests),
        runs=_join(schedule, records, grades),
        cases=cases_by_id,
        models=models_by_key,
        prices={
            name: prices.find(model)
            for name, model in models_by_key.items()
            if any(key.model == name for key in schedule)
        },
        journal=journal or {},
        labels=frozenset(
            m.inputs["operation labels"] for m in manifests if "operation labels" in m.inputs
        ),
    )


def _no_repeats(what: str, values: Iterable[object]) -> None:
    if repeated := [str(value) for value, count in Counter(values).items() if count > 1]:
        raise ValueError(f"{what} appears more than once: {repeated[0]}")


def _join(
    schedule: Sequence[RunKey], records: Sequence[RunRecord], grades: Sequence[Grade]
) -> tuple[Run, ...]:
    by_id = {grade.record_id: grade for grade in grades}
    if by_id.keys() != {record.record_id for record in records}:
        raise ValueError("the grades are for different records. Grade the records again")
    scheduled = set(schedule)
    replaced_by = {r.replaces: r.record_id for r in records if r.replaces is not None}
    runs = []
    for record in records:
        grade = by_id[record.record_id]
        if grade.key != record.key or grade.superseded_by != replaced_by.get(record.record_id):
            raise ValueError(f"the grade of {record.record_id} is out of date")
        if record.key not in scheduled:
            raise ValueError(f"record {record.record_id} was not scheduled: {record.key}")
        runs.append(Run(record, grade))
    _no_repeats("current record for", [run.record.key for run in runs if run.current])
    return tuple(runs)


def load_study(
    directories: Sequence[Path],
    *,
    grades: Path,
    cases: Sequence[Case],
    models: Path,
    prices: Path,
) -> Study:
    """Each directory holds one schedule, as `runner.execute` writes it."""
    journal: dict[str, Decimal] = {}
    for directory in directories:
        if (path := directory / "spend.jsonl").exists():
            for run, usd in read_journal(path).items():
                journal[run] = journal.get(run, Decimal(0)) + usd
    return build_study(
        manifests=[
            Manifest.model_validate_json((directory / "manifest.json").read_bytes())
            for directory in directories
        ],
        records=read_records(directory / "records.jsonl" for directory in directories),
        grades=[
            Grade.model_validate_json(line)
            for line in grades.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ],
        cases=cases,
        models=ModelTable.load(models),
        prices=PriceTable.load(prices),
        journal=journal,
    )


def read_journal(path: Path) -> dict[str, Decimal]:
    """USD by run. Unlike the ledger's own reader, this never repairs the file."""
    runs: dict[str, str] = {}
    amounts: dict[str, Decimal] = {}
    data = path.read_bytes()
    for line in data[: data.rfind(b"\n") + 1].decode("utf-8").splitlines():
        entry = json.loads(line)
        if entry["event"] == "reserved":
            runs[entry["request"]] = entry["run"]
        amounts[entry["request"]] = Decimal(entry["usd"])
    totals: dict[str, Decimal] = {}
    for request, usd in amounts.items():
        totals[runs[request]] = totals.get(runs[request], Decimal(0)) + usd
    return totals
