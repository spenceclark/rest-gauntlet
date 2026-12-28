"""python -m rest_gauntlet.analysis RUNS... See docs/analysis.md."""

import argparse
from pathlib import Path

from rest_gauntlet.contracts import Limits
from rest_gauntlet.effort import read_log
from rest_gauntlet.evaluation.cases import load_cases

from .data import load_study
from .distractors import Catalogue
from .report import write_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rest_gauntlet.analysis")
    parser.add_argument("runs", type=Path, nargs="+", help="directories written by the scheduler")
    parser.add_argument("--grades", type=Path, required=True, help="from evaluation grade")
    parser.add_argument("--cases", type=Path, required=True, help="the public case file")
    parser.add_argument("--models", type=Path, required=True, help="TOML of [[model]] entries")
    parser.add_argument("--prices", type=Path, default=Path("config/prices.toml"))
    parser.add_argument("--limits", type=Path, default=Path("config/limits.toml"))
    parser.add_argument("--effort", type=Path, help="add the effort table from this log")
    parser.add_argument("--labels", type=Path, default=Path("cases/operation-labels.yaml"))
    parser.add_argument(
        "--needed", type=Path, help="add the distractor tables, with this file from evaluation"
    )
    parser.add_argument("--out", type=Path, required=True, help="directory for the report")
    args = parser.parse_args(argv)
    study = load_study(
        args.runs,
        grades=args.grades,
        cases=load_cases(args.cases),
        models=args.models,
        prices=args.prices,
    )
    effort = read_log(args.effort) if args.effort else ()
    catalogue = Catalogue.load(args.labels, args.needed) if args.needed else None
    write_report(study, Limits.load(args.limits), args.out, effort, catalogue)
    if not catalogue:
        print("no distractor tables, because --needed was not given")
    print(f"wrote {args.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
