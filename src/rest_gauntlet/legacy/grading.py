"""`grade`: scores every stored run of a study with its own profile's keys. No model or API calls.

Each profile is graded alone, because a run's key does not say which profile it used.
"""

import argparse
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from rest_gauntlet.contracts import Split
from rest_gauntlet.evaluation.cases import check_used
from rest_gauntlet.evaluation.regrade import regrade

from .analysis.answers import (
    answer_problems,
    graded_cases,
    keys_digest,
    load_profile_keys,
    sealed_digest,
)
from .analysis.data import GRADES, SUMMARY, CellFiles, GradedRun, Grading, read_cells, read_freeze
from .analysis.questions import QuestionSet, load_questions
from .cases import ProfileKeys
from .fixture import HOME
from .profiles import Profile
from .study import StudyName, study_directory

# Inputs that differ between profiles by design, and what they must follow. Every profile must have
# them. Anything else must be the same in all four.
_FOLLOWS: Mapping[str, Callable[[Profile], str]] = {
    "spec": lambda profile: profile.contract,
    "records": lambda profile: profile.records,
}


def grade_study(
    study: StudyName,
    questions: QuestionSet,
    keys: Sequence[ProfileKeys],
    cells: Mapping[Profile, CellFiles],
    *,
    frozen_sha256: str | None = None,
) -> tuple[list[GradedRun], Grading]:
    """Raises ValueError if the questions, keys and runs do not belong together."""
    digest = sealed_digest(questions, keys)
    if frozen_sha256 is not None and digest != frozen_sha256:
        raise ValueError(
            f"these questions and keys have sha256 {digest}, and the study froze {frozen_sha256}"
        )
    if problems := answer_problems(questions, keys) + cell_problems(cells):
        raise ValueError("\n".join(problems))
    rows = []
    for profile, files in cells.items():
        check_used(questions.cases, files.manifest)
        mine = [item.keys[profile] for item in keys]
        expected = {key.case_id: key.expected.status for key in mine}
        rows += [
            GradedRun(profile=profile, expected=expected[grade.key.case_id], grade=grade)
            for grade in regrade(graded_cases(questions, mine), mine, files.records)
        ]
    return rows, Grading(
        study=study,
        questions_sha256=questions.digest,
        keys_sha256=keys_digest(keys),
        sealed_sha256=digest,
        frozen=frozen_sha256 is not None,
        unfinished=sum(
            len(set(f.manifest.schedule) - {r.key for r in f.records}) for f in cells.values()
        ),
        transitions={item.case_id: item.transition for item in keys},
    )


def cell_problems(cells: Mapping[Profile, CellFiles]) -> list[str]:
    """Why the profiles cannot be compared, from what the runner stored about each."""
    problems = []
    if missing := set(Profile) - set(cells):
        return [f"no runs for {', '.join(sorted(missing))}"]
    seen: dict[tuple[str, str], tuple[Profile, str]] = {}
    values: dict[str, dict[str, str]] = {}
    for profile in Profile:
        manifest = cells[profile].manifest
        problems += [
            f"{profile}: the manifest does not say which {name} it used"
            for name in _FOLLOWS
            if name not in manifest.inputs
        ]
        for name, value in manifest.inputs.items():
            side = _FOLLOWS[name](profile) if name in _FOLLOWS else ""
            values.setdefault(name, {})[side] = value
            other, before = seen.setdefault((name, side), (profile, value))
            if before != value:
                problems.append(f"{other} and {profile} ran with a different {name}")
        scheduled = set(manifest.schedule)
        if len(scheduled) != len(manifest.schedule):
            problems.append(f"{profile}: an attempt is scheduled twice")
        for record in cells[profile].records:
            where = f"{profile}: record {record.record_id}"
            if record.key not in scheduled:
                problems.append(f"{where} was not scheduled")
            for name, used in (("spec", record.spec_sha256), ("limits", record.limits_sha256)):
                if manifest.inputs.get(name, used) != used:
                    problems.append(f"{where} used another {name}")
    for name in _FOLLOWS:
        if len(found := values.get(name, {})) == 2 and len(set(found.values())) == 1:
            problems.append(f"{' and '.join(sorted(found))} have the same {name}")
    ids = Counter(r.record_id for files in cells.values() for r in files.records)
    problems += [f"record {name} is in two places" for name, n in ids.items() if n > 1]
    return problems


def to_jsonl(rows: Sequence[GradedRun]) -> str:
    return "".join(f"{row.model_dump_json()}\n" for row in rows)


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m rest_gauntlet.legacy grade")
    parser.add_argument("study")
    parser.add_argument("--cases", type=Path, required=True, help="the public question file")
    parser.add_argument("--keys", type=Path, required=True, help="the private key file")
    parser.add_argument("--home", type=Path, default=HOME)
    parser.add_argument(
        "--unfinished", action="store_true", help="grade a sealed study that stopped early"
    )
    parser.add_argument(
        "--verify", action="store_true", help="compare with the stored grades instead of writing"
    )
    args = parser.parse_args(arguments)
    directory = study_directory(args.study, args.home)
    questions, keys = load_questions(args.cases), load_profile_keys(args.keys)
    sealed = not questions.replay and questions.cases[0].split is Split.SCORED
    freeze = read_freeze(directory)
    if sealed and freeze is None:
        print("a sealed study needs its freeze.json", file=sys.stderr)
        return 1
    rows, grading = grade_study(
        args.study,
        questions,
        keys,
        read_cells(args.study, args.home),
        frozen_sha256=freeze.sealed_sha256 if freeze else None,
    )
    if sealed and grading.unfinished and not args.unfinished:
        # The plan allows no look at the scores while the study is running.
        print(f"{grading.unfinished} attempts have not run yet", file=sys.stderr)
        return 1
    files = {GRADES: to_jsonl(rows), SUMMARY: f"{grading.model_dump_json(indent=1)}\n"}
    if args.verify:
        same = all((directory / n).read_text(encoding="utf-8") == t for n, t in files.items())
        print("grades reproduce" if same else "grades differ", file=sys.stderr)
        return 0 if same else 1
    for name, text in files.items():
        (directory / name).write_text(text, encoding="utf-8", newline="\n")
    current = [row for row in rows if row.grade.superseded_by is None]
    print(f"graded {len(current)} attempts, and {len(rows) - len(current)} replaced outages")
    return 0
