"""python -m rest_gauntlet.benchmark run|stop|preflight|forecast. See docs/benchmark.md."""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from rest_gauntlet.contracts import GatewayFactory, Limits, Route, StrategyId
from rest_gauntlet.evaluation.cases import load_cases
from rest_gauntlet.evaluation.regrade import read_records
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.runner import PriceTable, ProviderModels, StopReason
from rest_gauntlet.spec import load_reduced_spec, load_whole_spec

from .forecast import Size, build_forecast, render
from .preflight import (
    SavingTransport,
    Support,
    check_endpoint,
    check_pair,
    fetch_endpoints,
    pair_table,
    pairs_json,
)
from .run import STOP_FILE, Plan, run_plan
from .setup import (
    ORIGIN,
    check_server,
    choose,
    fixture_token,
    load_models,
    load_strategies,
)


def _names(text: str) -> list[str]:
    return [name.strip() for name in text.split(",") if name.strip()]


def _strategies(text: str) -> list[StrategyId]:
    return [StrategyId(name.upper()) for name in _names(text)]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rest_gauntlet.benchmark")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="start a schedule, or resume it with the same options")
    run.add_argument("--attempts", type=int, required=True)
    run.add_argument("--seed", type=int, required=True)
    run.add_argument("--concurrency", type=int, default=4, help="runs at a time")
    run.add_argument("--only", type=_names, help="some case IDs from the file, with commas")
    run.add_argument("--replace-outages", action="store_true", help="rerun recorded outages only")
    check = commands.add_parser("preflight", help="check models, with one paid run for each pair")
    check.add_argument("--case", required=True, help="an easy question that needs the API")
    check.add_argument("--free", action="store_true", help="stop before the paid runs")
    for command in (run, check):
        command.add_argument("directory", type=Path, help="one for each schedule")
        command.add_argument("--cases", type=Path, required=True, help="the public case file")
        command.add_argument("--strategies", type=_strategies, required=True, help="such as A,B")
        command.add_argument("--ceiling", type=Decimal, required=True, help="USD, a hard limit")
        command.add_argument("--document", choices=("reduced", "whole"), default="reduced")
        command.add_argument("--tokens-a-minute", type=int, help="space out requests to fit this")
    stop = commands.add_parser("stop", help="let the runs in progress finish, then stop")
    stop.add_argument("directory", type=Path)
    cost = commands.add_parser("forecast", help="cost and duration of a larger schedule")
    cost.add_argument("directories", type=Path, nargs="+")
    cost.add_argument("--questions", type=int, default=40)
    cost.add_argument("--attempts", type=int, default=3)
    cost.add_argument("--concurrency", type=int, default=4)
    cost.add_argument("--also", type=_names, default=[], help="models to price that have not run")
    cost.add_argument("--out", type=Path, help="write here as well")
    for command in (run, check):
        command.add_argument("--models", type=_names, required=True, help="keys, with commas")
        command.add_argument("--limits", type=Path, default=Path("config/limits.toml"))
    for command in (run, check, cost):
        command.add_argument("--models-file", type=Path, default=Path("config/models.toml"))
        command.add_argument("--prices", type=Path, default=Path("config/prices.toml"))
    return parser


async def _run(args: argparse.Namespace) -> int:
    plan = _plan(args, only=args.only, attempts=args.attempts, seed=args.seed)
    check_server()
    async with ProviderModels() as models:
        reason = await run_plan(
            plan,
            args.directory,
            models=models,
            gateways=_gateways(plan.limits),
            ceiling=args.ceiling,
            replace_outages=args.replace_outages,
            say=_say,
        )
    return 0 if reason in (StopReason.FINISHED, StopReason.REQUESTED) else 1


def _plan(
    args: argparse.Namespace, *, only: Sequence[str] | None, attempts: int, seed: int
) -> Plan:
    cases = {case.id: case for case in load_cases(args.cases)}
    return Plan(
        cases=list((choose("case", cases, only) if only else cases).values()),
        strategies=load_strategies(args.strategies),
        models=choose("model", load_models(args.models_file), args.models),
        prices=PriceTable.load(args.prices),
        limits=Limits.load(args.limits),
        spec=load_whole_spec() if args.document == "whole" else load_reduced_spec(),
        attempts=attempts,
        seed=seed,
        concurrency=getattr(args, "concurrency", 1),
        tokens_a_minute=args.tokens_a_minute,
    )


def _gateways(limits: Limits) -> GatewayFactory:
    return http_gateway_factory(origin=ORIGIN, token=fixture_token(), limits=limits)


def _say(text: str) -> None:
    print(text, flush=True)


async def _preflight(args: argparse.Namespace) -> int:
    plan = _plan(args, only=[args.case], attempts=1, seed=1)
    names: dict[str, str | None] = {}
    blocked = False
    for key, model in plan.models.items():
        names[key] = None
        price = plan.prices.find(model)
        if model.route is not Route.OPENROUTER:
            _say(f"{key}: no public listing to check. Price is from {price.checked}")
            continue
        endpoint = check_endpoint(model, price, plan.limits, fetch_endpoints(model.model_id))
        names[key] = endpoint.provider_name
        _say(f"{key}: {'; '.join(endpoint.problems) or 'listing and prices match'}")
        blocked = blocked or bool(endpoint.problems)
    if args.free or blocked:
        return 1 if blocked else 0
    check_server()
    args.directory.mkdir(parents=True, exist_ok=True)
    transport = SavingTransport(args.directory / "responses.jsonl")
    async with ProviderModels(transport=transport) as models:
        await run_plan(
            plan,
            args.directory,
            models=models,
            gateways=_gateways(plan.limits),
            ceiling=args.ceiling,
            say=_say,
        )
    records = {r.key: r for r in read_records([args.directory / "records.jsonl"])}
    pairs = [
        check_pair(
            plan.models[key.model],
            key.strategy,
            records.get(key),
            plan.prices,
            names[key.model],
        )
        for key in sorted(plan.manifest().schedule, key=lambda k: (k.model, k.strategy))
    ]
    (args.directory / "preflight.json").write_text(pairs_json(pairs), encoding="utf-8")
    _say(pair_table(pairs))
    return 0 if all(pair.support is Support.SUPPORTED for pair in pairs) else 1


def _forecast(args: argparse.Namespace) -> int:
    models = load_models(args.models_file)
    text = render(
        build_forecast(
            read_records(directory / "records.jsonl" for directory in args.directories),
            models=models,
            prices=PriceTable.load(args.prices),
            size=Size(
                questions=args.questions, attempts=args.attempts, concurrency=args.concurrency
            ),
            also=list(choose("model", models, args.also)),
        )
    )
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    _say(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    # The Windows console may use a code page without every character printed here.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    match args.command:
        case "run":
            return asyncio.run(_run(args))
        case "preflight":
            return asyncio.run(_preflight(args))
        case "stop":
            if not (args.directory / "manifest.json").exists():
                raise SystemExit(f"{args.directory} holds no schedule")
            (args.directory / STOP_FILE).touch()
            _say("The runs in progress will finish first.")
            return 0
        case _:
            return _forecast(args)


if __name__ == "__main__":
    raise SystemExit(main())
