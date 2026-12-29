"""The 40 scored questions, published after the runs. Their hashes were committed before them."""

import hashlib
from pathlib import Path

from rest_gauntlet.evaluation.cases import case_problems, load_cases
from rest_gauntlet.evaluation.keys import digest, key_problems, load_keys

FOLDER = Path(__file__).parents[1] / "cases"
SEALED = FOLDER / "sealed"
CASES = load_cases(SEALED / "cases.yaml")
FROZEN = load_keys(SEALED / "keys.yaml")
CORRECTED = load_keys(SEALED / "keys-corrected.yaml")


def test_the_frozen_files_match_the_hashes_committed_before_the_run() -> None:
    assert digest(CASES, FROZEN) == (FOLDER / "sealed.sha256").read_text("utf-8").strip()
    needed = hashlib.sha256((SEALED / "needed.json").read_bytes()).hexdigest()
    assert needed == (FOLDER / "sealed-needed.sha256").read_text("utf-8").strip()


def test_the_set_is_complete_and_shares_no_template_with_the_development_cases() -> None:
    templates = (FOLDER / "dev" / "templates.txt").read_text("utf-8").split()
    assert case_problems(CASES, templates) == []
    assert key_problems(CASES, FROZEN) == []
    assert key_problems(CASES, CORRECTED) == []


def test_only_the_key_of_s18_was_corrected() -> None:
    before = {key.case_id: key for key in FROZEN}
    after = {key.case_id: key for key in CORRECTED}
    assert before.keys() == after.keys()
    assert [name for name in before if before[name] != after[name]] == ["s18"]
