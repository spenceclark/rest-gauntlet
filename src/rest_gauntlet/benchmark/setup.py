"""Loads everything a schedule needs, and hashes what must not change while it runs."""

import hashlib
import json
import os
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from importlib import import_module
from pathlib import Path

import httpx2
from pydantic import SecretStr

from rest_gauntlet.analysis.data import ModelTable
from rest_gauntlet.contracts import (
    Case,
    GatewayFactory,
    Limits,
    ModelConfig,
    ReducedSpec,
    RunKey,
    Strategy,
    StrategyContext,
    StrategyId,
)
from rest_gauntlet.evaluation.cases import cases_digest
from rest_gauntlet.runner import PriceTable

ROOT = Path(__file__).parents[3]
ORIGIN = "http://127.0.0.1:8608"
API_VERSION = 608
FIXTURE_HOME = Path(
    os.environ.get("REST_GAUNTLET_FIXTURE_HOME", Path.home() / ".rest-gauntlet" / "fixture")
)

# Each is `module:name`, called with no arguments. Imported only when used.
STRATEGIES = {
    StrategyId.A: "rest_gauntlet.strategies.full_spec:FullSpecStrategy",
    StrategyId.B: "rest_gauntlet.strategies.discovery:DiscoveryStrategy",
    StrategyId.C: "rest_gauntlet.strategies.domain:skill_strategy",
    StrategyId.D: "rest_gauntlet.strategies.domain:overlay_strategy",
    StrategyId.E: "rest_gauntlet.strategies.generated_tools:GeneratedTools",
    StrategyId.F: "rest_gauntlet.strategies.code_mode:CodeModeStrategy",
    StrategyId.F2: "rest_gauntlet.strategies.code_mode_full:FullResponseCodeMode",
    StrategyId.A_ALL: "rest_gauntlet.strategies.whole_spec:WholeSpecStrategy",
    StrategyId.F_ALL: "rest_gauntlet.strategies.whole_spec:WholeSpecCodeMode",
}

# At least what the whole API document counts as, for the spend reservation. OpenAI's token count
# endpoint says 237,206 for this model. Without an entry, every byte is reserved as a token.
WHOLE_SPEC_TOKENS = {"gpt-6.3-astra": 240_000}

LABELS = ROOT / "cases/operation-labels.yaml"

# What can change how an agent behaves. Reporting code is left out, so fixing it does not stop a
# schedule from resuming.
_BEHAVIOUR = ("src/rest_gauntlet", "worker", "uv.lock")
_NOT_BEHAVIOUR = (
    "src/rest_gauntlet/analysis/",
    "src/rest_gauntlet/benchmark/",
    "src/rest_gauntlet/evaluation/",
    "src/rest_gauntlet/stubs/",
    "src/rest_gauntlet/cli.py",
    "src/rest_gauntlet/doctor.py",
    "src/rest_gauntlet/effort.py",
)


def load_models(path: Path) -> dict[str, ModelConfig]:
    table = ModelTable.load(path)
    models = {model.key: model for model in table.model}
    if len(models) != len(table.model):
        raise ValueError(f"{path}: a model key appears twice")
    return models


def choose[K, V](what: str, available: Mapping[K, V], wanted: Iterable[K]) -> dict[K, V]:
    wanted = list(wanted)
    if missing := [str(name) for name in wanted if name not in available]:
        known = ", ".join(map(str, available))
        raise LookupError(f"no {what} {', '.join(missing)}. There is: {known}")
    return {name: available[name] for name in wanted}


def load_strategies(ids: Iterable[StrategyId]) -> dict[StrategyId, Strategy]:
    found: dict[StrategyId, Strategy] = {}
    for strategy_id, target in choose("strategy", STRATEGIES, ids).items():
        module, name = target.split(":")
        strategy: Strategy = getattr(import_module(module), name)()
        if strategy.id is not strategy_id:
            raise ValueError(f"{target} is strategy {strategy.id}, not {strategy_id}")
        found[strategy_id] = strategy
    return found


async def check_strategies(
    strategies: Iterable[Strategy], gateways: GatewayFactory, spec: ReducedSpec
) -> None:
    """Opens each one, so that a missing build is found before anything is paid for."""
    for strategy in strategies:
        key = RunKey(case_id="open-check", strategy=strategy.id, model="none", attempt=1)
        async with gateways(key) as gateway, strategy.open(StrategyContext(gateway, spec)):
            pass


def fixture_token() -> SecretStr:
    return SecretStr(json.loads((FIXTURE_HOME / "api.json").read_bytes())["api_token"])


def check_server(origin: str = ORIGIN) -> None:
    try:
        version = httpx2.get(f"{origin}/api/", timeout=10).json().get("apiVersion")
    except (httpx2.HTTPError, ValueError) as error:
        raise RuntimeError(f"the fixture is not answering at {origin}: {error}") from error
    if version != API_VERSION:
        raise RuntimeError(f"{origin} serves API {version}, not {API_VERSION}")


def schedule_inputs(
    *,
    cases: Sequence[Case],
    models: Iterable[ModelConfig],
    prices: PriceTable,
    limits: Limits,
    spec: ReducedSpec,
    concurrency: int,
    tokens_a_minute: int | None = None,
) -> dict[str, str]:
    """Everything a resumed schedule must share with its first start."""
    inputs = {
        "limits": limits.digest(),
        "spec": spec.sha256,
        "cases": cases_digest(cases),
        "fixture": hashlib.sha256((ROOT / "fixture/lock.json").read_bytes()).hexdigest(),
        # No run reads the labels, but the analysis must use the ones fixed before the first run.
        "operation labels": hashlib.sha256(LABELS.read_bytes()).hexdigest(),
        "code": code_digest(),
        "concurrency": str(concurrency),
    }
    if tokens_a_minute is not None:
        inputs["tokens a minute"] = str(tokens_a_minute)
    for model in models:
        inputs[f"model {model.key}"] = _digest(model.model_dump_json())
        inputs[f"price {model.key}"] = _digest(prices.find(model).model_dump_json())
    return inputs


def _digest(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def code_digest(root: Path = ROOT) -> str:
    """Covers uncommitted and new files too, but not ignored ones."""
    names = git("ls-files", "-z", "-co", "--exclude-standard", "--", *_BEHAVIOUR, root=root)
    digest = hashlib.sha256()
    for name in sorted(set(filter(None, names.split("\0")))):
        path = root / name
        if name.startswith(_NOT_BEHAVIOUR) or not path.is_file():
            continue
        digest.update(f"{name}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


def git(*args: str, root: Path = ROOT) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=True, encoding="utf-8"
    )
    return done.stdout
