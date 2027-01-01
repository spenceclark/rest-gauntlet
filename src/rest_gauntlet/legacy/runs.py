"""The commands `pilot`, `freeze` and `run`. See docs/legacy-runs.md."""

import argparse
import asyncio
import os
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path

import yaml

from rest_gauntlet.benchmark.preflight import (
    SavingTransport,
    Support,
    check_endpoint,
    check_pair,
    fetch_endpoints,
    pair_table,
)
from rest_gauntlet.benchmark.setup import ROOT, choose, load_models
from rest_gauntlet.contracts import Limits, Route, StrategyId
from rest_gauntlet.evaluation.cases import load_cases
from rest_gauntlet.runner import PriceTable, ProviderModels

from .fixture import HOME
from .profiles import Profile
from .run_cases import (
    Question,
    load_paired_cases,
    paired_digest,
    paired_questions,
    plain_questions,
)
from .run_execute import (
    FixtureCopies,
    StudyStop,
    latest,
    load_manifest,
    read_cell,
    request_stop,
    run_study,
)
from .run_freeze import load_freeze, make_freeze
from .run_ledger import load_cap
from .run_plan import (
    Options,
    Stage,
    StudyPlan,
    load_specs,
    load_study_strategies,
    records_digests,
)
from .run_schedule import GUIDED
from .run_status import exposure_report, study_status
from .study import study_directory

MODELS = ("deepseek-v4.1-flash", "sol-6.2")
GUIDED_MODELS = ("deepseek-v4.1-flash",)
SEED = 20270101


def pilot(arguments: list[str]) -> int:
    """Preflight, the pilot, the replay of Part 1's questions, and any recheck."""
    parser = _parser("pilot", "runs development questions in all four profiles")
    _run_options(parser)
    _design_options(parser, attempts=1)
    parser.add_argument("--case", action="append", help="only this question. Can be repeated")
    parser.add_argument(
        "--preflight",
        action="store_true",
        help="check listings and prices first, and usage and cost afterwards",
    )
    parser.add_argument(
        "--exposure", action="store_true", help="what each question met, from the traces"
    )
    args = parser.parse_args(arguments)
    if (code := _control(args)) is not None:
        return code
    questions, extra = _questions(parser, args)
    if args.case:
        by_id = {question.case.id: question for question in questions}
        questions = tuple(choose("question", by_id, args.case).values())
    if args.exposure:
        print(exposure_report(args.study, questions, load_specs(), HOME))
        return 0
    stage = Stage.PREFLIGHT if args.preflight else Stage.DEVELOPMENT
    return _go(args, _plan(args, stage, questions, _options(args), extra))


def run(arguments: list[str]) -> int:
    """The sealed study. Every choice comes from its freeze."""
    parser = _parser("run", "runs a frozen study, or resumes it")
    _run_options(parser)
    args = parser.parse_args(arguments)
    if (code := _control(args)) is not None:
        return code
    questions, extra = _questions(parser, args)
    load_freeze(args.study, HOME)
    options = load_manifest(args.study, HOME).options
    return _go(args, _plan(args, Stage.SEALED, questions, options, extra))


def freeze(arguments: list[str]) -> int:
    """Fixes the sealed study before it starts. Calls no model."""
    parser = _parser("freeze", "fixes a sealed study, so that `run` can start it")
    parser.add_argument("--cases", type=Path, required=True, help="the sealed question file")
    _design_options(parser, attempts=3)
    parser.add_argument(
        "--sealed-sha256", required=True, help="of questions and keys, from the keys' owner"
    )
    parser.add_argument(
        "--review", type=Path, action="append", required=True, help="the pilot's review"
    )
    parser.add_argument(
        "--from",
        dest="pilots",
        action="append",
        required=True,
        help="a study to take costs from. Can be repeated",
    )
    parser.add_argument(
        "--assume",
        type=_assumed,
        action="append",
        default=[],
        help="USD for one run of what no pilot ran, such as deepseek-v4.1-flash/C=0.0025",
    )
    args = parser.parse_args(arguments)
    questions, extra = _questions(parser, args)
    frozen = make_freeze(
        _plan(args, Stage.SEALED, questions, _options(args), extra),
        paired_sha256=extra.get("pairs", ""),
        sealed_sha256=args.sealed_sha256,
        reviews=args.review,
        pilots=args.pilots,
        assumed=dict(args.assume),
        cap=load_cap(),
        home=HOME,
    )
    uncached = frozen.uncached_forecast_usd
    print(
        f"frozen at {frozen.commit}. Forecast ${frozen.forecast_usd:.2f}, or "
        + ("unknown" if uncached is None else f"${uncached:.2f}")
        + f" with no caching at all. ${frozen.spent_usd:.2f} of ${frozen.cap_usd} is spent.\n"
        f"study.json is {frozen.study_sha256}"
    )
    return 0


def _parser(command: str, description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=f"python -m rest_gauntlet.legacy {command}", description=description
    )
    parser.add_argument("study", help="a name of its own for each schedule, such as pilot-1")
    return parser


def _run_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cases", type=Path, help="the public question file")
    parser.add_argument("--ceiling", type=Decimal, help="USD for this study, below the shared cap")
    parser.add_argument(
        "--replace-outages", action="store_true", help="run recorded outages again, and no others"
    )
    parser.add_argument("--status", action="store_true", help="show progress, and run nothing")
    parser.add_argument("--stop", action="store_true", help="let the runs in progress finish")


def _design_options(parser: argparse.ArgumentParser, *, attempts: int) -> None:
    parser.add_argument("--models", type=_names, default=MODELS, help="keys, with commas")
    parser.add_argument(
        "--guided", action="store_true", help="add B, C and D on Enterprise, with DeepSeek"
    )
    parser.add_argument("--attempts", type=int, default=attempts)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--concurrency", type=int, default=4, help="runs at a time")
    parser.add_argument(
        "--tokens-a-minute",
        type=_tokens,
        action="append",
        default=[],
        help="space out one model's requests, such as sol-6.2=1000000",
    )


def _names(text: str) -> tuple[str, ...]:
    return tuple(name.strip() for name in text.split(",") if name.strip())


def _tokens(text: str) -> tuple[str, int]:
    model, _, tokens = text.partition("=")
    return model, int(tokens)


def _assumed(text: str) -> tuple[tuple[str, StrategyId], Decimal]:
    cell, _, usd = text.partition("=")
    model, _, strategy = cell.partition("/")
    return (model, StrategyId(strategy.upper())), Decimal(usd)


def _control(args: argparse.Namespace) -> int | None:
    if args.status:
        print(study_status(args.study, HOME))
        return 0
    if args.stop:
        request_stop(args.study, HOME)
        print("The runs in progress will finish first.")
        return 0
    return None


def _questions(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> tuple[tuple[Question, ...], dict[str, str]]:
    """Takes a Part 2 file of pairs, or a Part 1 file of plain questions."""
    if args.cases is None:
        parser.error("--cases is needed")
    rows = yaml.safe_load(args.cases.read_text(encoding="utf-8"))["cases"]
    if rows and "pair_id" in rows[0]:
        paired = load_paired_cases(args.cases)
        return paired_questions(paired), {"pairs": paired_digest(paired)}
    return plain_questions(load_cases(args.cases)), {}


def _options(args: argparse.Namespace) -> Options:
    guided = {name: GUIDED for name in GUIDED_MODELS if name in args.models}
    return Options(
        models=args.models,
        guided=guided if args.guided else {},
        attempts=args.attempts,
        seed=args.seed,
        concurrency=args.concurrency,
        tokens_a_minute=dict(args.tokens_a_minute),
    )


def _plan(
    args: argparse.Namespace,
    stage: Stage,
    questions: Sequence[Question],
    options: Options,
    extra: Mapping[str, str],
) -> StudyPlan:
    return StudyPlan(
        study=args.study,
        stage=stage,
        questions=questions,
        options=options,
        strategies=load_study_strategies(options.strategies()),
        models=choose("model", load_models(ROOT / "config/models.toml"), options.models),
        prices=PriceTable.load(ROOT / "config/prices.toml"),
        limits=Limits.load(ROOT / "config/limits.toml"),
        specs=load_specs(),
        records=records_digests(),
        extra=extra,
    )


def _go(args: argparse.Namespace, plan: StudyPlan) -> int:
    if os.environ.get("CI"):
        raise SystemExit("no paid run may start from CI")
    names: dict[str, str | None] = {}
    if plan.stage is Stage.PREFLIGHT and not _listings_match(plan, names):
        return 1
    reason = asyncio.run(_paid(args, plan))
    if plan.stage is Stage.PREFLIGHT:
        return 0 if _pairs_work(plan, names) else 1
    return 0 if reason in (StudyStop.FINISHED, StudyStop.REQUESTED) else 1


async def _paid(args: argparse.Namespace, plan: StudyPlan) -> StudyStop:
    transport = None
    if plan.stage is Stage.PREFLIGHT:
        directory = study_directory(plan.study, HOME)
        directory.mkdir(parents=True, exist_ok=True)
        transport = SavingTransport(directory / "responses.jsonl")
    async with ProviderModels(transport=transport) as models:
        return await run_study(
            plan,
            models=models,
            environment=FixtureCopies(),
            cap=load_cap(),
            ceiling=args.ceiling,
            replace_outages=args.replace_outages,
            home=HOME,
            say=_say,
        )


def _say(text: str) -> None:
    print(text, flush=True)


def _listings_match(plan: StudyPlan, names: dict[str, str | None]) -> bool:
    """Free. Compares each OpenRouter model with its public listing, and fills in `names`."""
    good = True
    for key, model in plan.models.items():
        names[key] = None
        price = plan.prices.find(model)
        if model.route is not Route.OPENROUTER:
            _say(f"{key}: no public listing to check. Price is from {price.checked}")
            continue
        endpoint = check_endpoint(model, price, plan.limits, fetch_endpoints(model.model_id))
        names[key] = endpoint.provider_name
        _say(f"{key}: {'; '.join(endpoint.problems) or 'listing and prices match'}")
        good = good and not endpoint.problems
    return good


def _pairs_work(plan: StudyPlan, names: Mapping[str, str | None]) -> bool:
    good = True
    for profile in Profile:
        records = latest(read_cell(plan.study, profile, HOME))
        pairs = [
            check_pair(
                plan.models[key.run.model],
                key.run.strategy,
                records.get(key.run),
                plan.prices,
                names[key.run.model],
            )
            for key in plan.manifest().schedule
            if key.profile is profile
        ]
        _say(f"\n{profile}\n{pair_table(pairs)}")
        good = good and all(pair.support is Support.SUPPORTED for pair in pairs)
    return good
