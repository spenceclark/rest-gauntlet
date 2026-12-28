"""One paid run of one smoke question, to show that a strategy works with a real model.

    uv run python scripts/paid_check.py rest_gauntlet.strategies.full_spec:FullSpecStrategy

Needs the running fixture and OPENROUTER_API_KEY. The run is stored under runs/, which git
ignores. It never loads the answers: grade it afterwards with the command it prints. The model is
a cheap one for this check only. The benchmark's own models are chosen at gate G2.
"""

import argparse
import asyncio
import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from importlib import import_module
from pathlib import Path

from pydantic import SecretStr

from rest_gauntlet.contracts import Family, Limits, ModelConfig, Route, RunOutcome, Strategy
from rest_gauntlet.evaluation.cases import load_cases
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.runner import (
    BenchmarkRunLoop,
    Manifest,
    Price,
    PriceTable,
    ProviderModels,
    RunStore,
    build_schedule,
    execute,
)
from rest_gauntlet.runner.pricing import Rates
from rest_gauntlet.spec import load_reduced_spec

ROOT = Path(__file__).parents[1]
CASES = ROOT / "tests/data/smoke-cases.yaml"
KEYS = ROOT / "tests/data/smoke-keys.yaml"
ORIGIN = "http://127.0.0.1:8608"
FIXTURE_HOME = Path(
    os.environ.get("REST_GAUNTLET_FIXTURE_HOME", Path.home() / ".rest-gauntlet" / "fixture")
)
MODEL = ModelConfig(
    key="paid-check",
    family=Family.DEEPSEEK,
    route=Route.OPENROUTER,
    model_id="deepseek/deepseek-v4.1-flash-1214",
    upstream="deepinfra/fp8",
    settings={"max_tokens": 4000},
)
PRICE = Price(
    route=MODEL.route,
    model_id=MODEL.model_id,
    upstream=MODEL.upstream,
    source="https://openrouter.ai/api/v1/models/deepseek/deepseek-v4.1-flash-1214/endpoints",
    checked=date(2026, 12, 28),
    rates=Rates(input=Decimal("0.098"), output=Decimal("0.294"), cache_read=Decimal("0.0029")),
)


async def check(strategy: Strategy, case_id: str, ceiling: Decimal, directory: Path) -> bool:
    limits = Limits.load(ROOT / "config/limits.toml")
    spec = load_reduced_spec()
    cases = {case.id: case for case in load_cases(CASES)}
    token = json.loads((FIXTURE_HOME / "api.json").read_bytes())["api_token"]
    schedule = build_schedule(
        case_ids=[case_id], strategies=[strategy.id], models=[MODEL.key], attempts=1, seed=1
    )
    inputs = {"limits": limits.digest(), "spec": spec.sha256}
    manifest = Manifest(seed=1, inputs=inputs, schedule=schedule)
    with RunStore.open(directory, manifest) as store:
        ledger = store.ledger(ceiling)
        async with ProviderModels() as models:
            loop = BenchmarkRunLoop(
                models=models,
                gateways=http_gateway_factory(origin=ORIGIN, token=SecretStr(token), limits=limits),
                spec=spec,
                limits=limits,
                prices=PriceTable(price=(PRICE,)),
                ledger=ledger,
            )
            reason = await execute(
                store,
                loop,
                cases=cases,
                strategies={strategy.id: strategy},
                models={MODEL.key: MODEL},
                concurrency=1,
                ledger=ledger,
            )
        print(f"stopped: {reason}")
        for record in store.records:
            print(f"outcome: {record.outcome} {record.error or ''}\nanswer: {record.final_text}")
            for call in record.tool_calls:
                print(f"call: {call.name} {call.arguments} failed={call.failed}")
            for event in record.gateway_events:
                print(f"http: {event.path}?{event.query} {event.outcome} {event.status_code}")
            for use in record.usage:
                print(
                    f"usage: {use.upstream} uncached={use.uncached_input_tokens} "
                    f"cache_read={use.cache_read_tokens} output={use.output_tokens} "
                    f"cost={use.provider_cost} {use.error or ''}"
                )
        return all(record.outcome is RunOutcome.COMPLETED for record in store.records)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("strategy", help="module:Class")
    parser.add_argument("--case", default="smoke-ipn")
    parser.add_argument("--ceiling", type=Decimal, default=Decimal("0.25"), help="USD")
    args = parser.parse_args()
    module, name = args.strategy.split(":")
    strategy: Strategy = getattr(import_module(module), name)()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    directory = ROOT / "runs" / f"paid-check-{strategy.id}-{stamp}".lower()
    completed = asyncio.run(check(strategy, args.case, args.ceiling, directory))
    shown = directory.relative_to(ROOT).as_posix()
    print(
        f"grade with: uv run python -m rest_gauntlet.evaluation grade {shown}/records.jsonl"
        f" --out {shown}/grades.jsonl --cases {CASES.relative_to(ROOT).as_posix()}"
        f" --keys {KEYS.relative_to(ROOT).as_posix()}"
    )
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
