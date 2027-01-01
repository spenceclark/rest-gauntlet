import json
from pathlib import Path

import pytest

from rest_gauntlet.legacy.cases import PairedCase
from rest_gauntlet.legacy.run_cases import load_paired_cases, paired_digest

from .helpers import paired_cases


def write(path: Path, cases: tuple[PairedCase, ...], **more: object) -> Path:
    # JSON is also YAML.
    rows = [paired.model_dump(mode="json") for paired in cases]
    path.write_text(json.dumps({"cases": rows, **more}), encoding="utf-8")
    return path


def test_a_file_loads_in_order_and_the_digest_covers_the_grouping(tmp_path: Path) -> None:
    cases = paired_cases(2)
    assert load_paired_cases(write(tmp_path / "cases.yaml", cases)) == cases
    regrouped = (cases[0].model_copy(update={"group_id": "other"}), *cases[1:])
    assert len({paired_digest(c) for c in (cases, regrouped, cases[::-1])}) == 3


def test_repeated_questions_and_anything_but_questions_are_refused(tmp_path: Path) -> None:
    cases = paired_cases(1)
    with pytest.raises(ValueError, match="appear twice: pair-0-focal"):
        load_paired_cases(write(tmp_path / "twice.yaml", (*cases, cases[0])))
    with pytest.raises(ValueError, match="keys"):
        load_paired_cases(write(tmp_path / "keys.yaml", cases, keys=[]))
