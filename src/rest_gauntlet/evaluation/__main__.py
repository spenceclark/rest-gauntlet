"""python -m rest_gauntlet.evaluation check|grade|needed. See docs/cases.md."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from rest_gauntlet.analysis.distractors import Catalogue, needed_distractors
from rest_gauntlet.runner import Manifest

from .cases import case_problems, check_used, load_cases
from .keys import digest, key_problems, load_keys
from .regrade import read_records, regrade, to_jsonl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rest_gauntlet.evaluation")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check a complete case set and print its hash")
    check.add_argument("--other-templates", type=Path, help="the other split's IDs, one per line")
    again = commands.add_parser("grade", help="grade stored run records")
    again.add_argument("records", type=Path, nargs="+", help="JSON Lines files of run records")
    again.add_argument("--out", type=Path, required=True)
    again.add_argument(
        "--verify", action="store_true", help="compare with --out instead of writing it"
    )
    for command in (check, again):
        command.add_argument("--cases", type=Path, required=True)
        command.add_argument("--keys", type=Path, required=True)
    needed = commands.add_parser("needed", help="list the distractors that questions need")
    needed.add_argument("--keys", type=Path, required=True)
    needed.add_argument("--labels", type=Path, default=Path("cases/operation-labels.yaml"))
    needed.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "needed":
        found = needed_distractors(load_keys(args.keys), Catalogue.load(args.labels))
        args.out.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"{len(found)} questions need a distractor")
        return 0

    cases, keys = load_cases(args.cases), load_keys(args.keys)
    if args.command == "check":
        lines = args.other_templates.read_text("utf-8").split("\n") if args.other_templates else []
        templates = [line.strip() for line in lines if line.strip()]
        problems = case_problems(cases, templates) + key_problems(cases, keys)
        for problem in problems:
            print(problem, file=sys.stderr)
        if problems:
            return 1
        print(f"{len(cases)} cases, sha256 {digest(cases, keys)}")
        return 0

    for path in args.records:
        if (manifest := path.with_name("manifest.json")).exists():
            check_used(cases, Manifest.model_validate_json(manifest.read_bytes()))
    grades = regrade(cases, keys, read_records(args.records))
    text = to_jsonl(grades)
    if args.verify:
        same = args.out.read_text("utf-8") == text
        print("scores reproduce" if same else "scores differ", file=sys.stderr)
        return 0 if same else 1
    args.out.write_text(text, encoding="utf-8", newline="\n")
    current = [item for item in grades if item.superseded_by is None]
    for verdict, count in sorted(Counter(item.verdict for item in current).items()):
        print(f"{count:6}  {verdict}")
    if len(current) < len(grades):
        print(f"{len(grades) - len(current):6}  replaced outages, not scored")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
