"""What a study runs, and everything that must not change until it is finished."""

import hashlib
import json
import platform
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

from pydantic import Field

from rest_gauntlet.benchmark.setup import (
    _BEHAVIOUR,
    _NOT_BEHAVIOUR,
    ROOT,
    git,
    load_strategies,
    schedule_inputs,
)
from rest_gauntlet.contracts import (
    Limits,
    ModelConfig,
    ReducedSpec,
    Strategy,
    StrategyId,
)
from rest_gauntlet.contracts._base import Contract
from rest_gauntlet.runner import Manifest, PriceTable

from . import fixture
from .contract import load_contract_spec
from .profiles import ApiContract, Profile, Records
from .run_cases import Question
from .run_schedule import build_study_schedule
from .study import StudyKey, StudyName

# Grading and reporting, so that fixing them does not stop a study from resuming.
_NOT_BEHAVIOUR_HERE = (
    *_NOT_BEHAVIOUR,
    "src/rest_gauntlet/legacy/analysis/",
    "src/rest_gauntlet/legacy/case_checks.py",
    "src/rest_gauntlet/legacy/demo.py",
    "src/rest_gauntlet/legacy/grading.py",
    "src/rest_gauntlet/legacy/report.py",
)

# Part 1's C and D describe the original names and formats, so these need facts of their own.
_GUIDANCE = "rest_gauntlet.legacy.facts"
_GUIDED = {StrategyId.C: "skill_strategy", StrategyId.D: "overlay_strategy"}


class Stage(StrEnum):
    PREFLIGHT = "preflight"
    DEVELOPMENT = "development"
    """The pilot, the replay of Part 1's questions, and any recheck."""
    SEALED = "sealed"


class Options(Contract):
    """The choices that a command makes. A freeze stores them, so `run` needs none of them."""

    models: tuple[str, ...] = Field(min_length=1)
    guided: dict[str, tuple[StrategyId, ...]] = Field(
        default_factory=dict, description="Optional arms by model"
    )
    attempts: int = Field(ge=1)
    seed: int
    concurrency: int = Field(default=4, ge=1)
    tokens_a_minute: dict[str, int] = Field(
        default_factory=dict, description="By model, to space out requests to one provider"
    )

    def strategies(self) -> list[StrategyId]:
        return sorted({StrategyId.E}.union(*self.guided.values()))


class StudyManifest(Contract):
    """`study.json`. `inputs` are common to all profiles, and `cells` holds what differs."""

    study: StudyName
    stage: Stage
    options: Options
    inputs: dict[str, str]
    cells: dict[Profile, dict[str, str]]
    schedule: tuple[StudyKey, ...] = Field(min_length=1)

    def cell(self, profile: Profile) -> Manifest:
        """Part 1's manifest for one profile's directory."""
        return Manifest(
            seed=self.options.seed,
            inputs=self.inputs | self.cells[profile],
            schedule=tuple(key.run for key in self.schedule if key.profile is profile),
        )

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def changes(self, wanted: StudyManifest) -> list[str]:
        """Names of what differs."""
        mine, theirs = self._flat(), wanted._flat()
        return sorted(name for name in mine | theirs if mine.get(name) != theirs.get(name))

    def _flat(self) -> dict[str, object]:
        cells = {
            f"{name} of {profile}": value
            for profile, cell in self.cells.items()
            for name, value in cell.items()
        }
        options = {name: getattr(self.options, name) for name in Options.model_fields}
        top = {"study": self.study, "stage": self.stage, "schedule": self.schedule}
        return {**self.inputs, **cells, **options, **top}


@dataclass(frozen=True)
class StudyPlan:
    """The same plan resumes a study, and a different one is refused."""

    study: StudyName
    stage: Stage
    questions: Sequence[Question]
    options: Options
    strategies: Mapping[StrategyId, Strategy]
    models: Mapping[str, ModelConfig]
    prices: PriceTable
    limits: Limits
    specs: Mapping[ApiContract, ReducedSpec]
    records: Mapping[Records, str]
    """A digest of the table fingerprints that each fixture copy must have."""
    extra: Mapping[str, str] = field(default_factory=dict)
    """More inputs that must not change."""

    def manifest(self) -> StudyManifest:
        specs = {contract: self.specs[contract].sha256 for contract in ApiContract}
        for what, values in (("API contracts", specs), ("records", self.records)):
            if len(set(values.values())) != 2:
                raise ValueError(f"the two {what} are the same, so the profiles do not differ")
        inputs = schedule_inputs(
            cases=[question.case for question in self.questions],
            models=[self.models[name] for name in self.options.models],
            prices=self.prices,
            limits=self.limits,
            spec=self.specs[ApiContract.ORIGINAL],
            concurrency=self.options.concurrency,
        )
        # An option, and it belongs to each cell.
        del inputs["concurrency"], inputs["spec"]
        inputs |= {"code": study_code_digest(), "python": platform.python_version(), **self.extra}
        return StudyManifest(
            study=self.study,
            stage=self.stage,
            options=self.options,
            inputs=inputs,
            # Two profiles share a document, and two share records, because each comes from here.
            cells={
                profile: {
                    "spec": specs[profile.contract],
                    "records": self.records[profile.records],
                }
                for profile in Profile
            },
            schedule=build_study_schedule(
                study=self.study,
                questions=self.questions,
                models=self.options.models,
                guided=self.options.guided,
                attempts=self.options.attempts,
                seed=self.options.seed,
            ),
        )


def study_code_digest(root: Path = ROOT) -> str:
    """As Part 1's `code_digest`, without Part 2's grading and reporting."""
    names = git("ls-files", "-z", "-co", "--exclude-standard", "--", *_BEHAVIOUR, root=root)
    digest = hashlib.sha256()
    for name in sorted(set(filter(None, names.split("\0")))):
        path = root / name
        if name.startswith(_NOT_BEHAVIOUR_HERE) or not path.is_file():
            continue
        digest.update(f"{name}\0{file_digest(path)}\n".encode())
    return digest.hexdigest()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_specs() -> dict[ApiContract, ReducedSpec]:
    return {contract: load_contract_spec(contract) for contract in ApiContract}


def records_digests() -> dict[Records, str]:
    """From the lock files, without touching a database."""
    if not fixture.LOCK.exists():
        raise RuntimeError(f"{fixture.LOCK} is missing, so the modified records are not known")
    return {
        records: hashlib.sha256(
            json.dumps(fixture.expected(records), sort_keys=True).encode()
        ).hexdigest()
        for records in Records
    }


def load_study_strategies(ids: Iterable[StrategyId]) -> dict[StrategyId, Strategy]:
    """E and B are Part 1's. C and D come from Part 2's own facts."""
    wanted = list(ids)
    found = load_strategies(i for i in wanted if i not in _GUIDED)
    for strategy_id in (i for i in wanted if i in _GUIDED):
        if find_spec(_GUIDANCE) is None:
            raise RuntimeError(f"strategy {strategy_id} needs {_GUIDANCE}, which is not built yet")
        strategy: Strategy = getattr(import_module(_GUIDANCE), _GUIDED[strategy_id])()
        if strategy.id is not strategy_id:
            raise ValueError(f"{_GUIDANCE} gave strategy {strategy.id}, not {strategy_id}")
        found[strategy_id] = strategy
    return found
