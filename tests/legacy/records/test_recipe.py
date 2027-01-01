"""The recipe's text and its lock file. No database needed."""

import hashlib
import json
import re

from rest_gauntlet.benchmark.setup import ROOT
from rest_gauntlet.legacy.fixture import LOCK, RECIPE

SQL = RECIPE.read_text(encoding="utf-8")
# Comments may use any word.
CODE = re.sub(r"--.*", "", SQL)
RECORDED = json.loads(LOCK.read_text(encoding="utf-8"))
README = (ROOT / "fixture/legacy/recipe/README.md").read_text(encoding="utf-8")


def test_the_lock_is_for_this_recipe() -> None:
    assert hashlib.sha256(RECIPE.read_bytes()).hexdigest() == RECORDED["recipe_sha256"]


def test_nothing_in_the_recipe_can_differ_between_builds() -> None:
    banned = r"\b(now|random|gen_random_uuid|nextval|clock_timestamp|current_\w+|localtime\w*)\b"
    assert re.findall(banned, CODE, re.IGNORECASE) == []


def test_the_recipe_leaves_the_transaction_to_build() -> None:
    # BEGIN and END inside the check block belong to PL/pgSQL.
    outside = re.sub(r"\$check\$.*?\$check\$", "", CODE, flags=re.DOTALL)
    assert re.findall(r"^\s*(BEGIN|COMMIT|ROLLBACK)\b", outside, re.MULTILINE) == []


def test_every_change_is_documented_and_has_an_effect() -> None:
    named = {
        name for line in re.findall(r"^-- change: (.+)$", SQL, re.M) for name in line.split(", ")
    }
    assert named == RECORDED["coverage"].keys()
    assert named == set(
        re.findall(r"^\| `([a-z-]+)` \| [A-Z]\w+ \| (?:Silent|Visible)", README, re.M)
    )
    for change, counts in RECORDED["coverage"].items():
        for kind, (touched, total) in counts.items():
            assert 0 < touched < total, f"{change}: {kind}"


def test_only_the_expected_tables_change() -> None:
    untouched = (
        "part_part",
        "part_bomitem",
        "part_partpricing",
        "build_",
        "order_transfer",
        "order_return",
    )
    changed = RECORDED["changed_tables"]
    assert changed.keys() == RECORDED["rows"].keys()
    assert [name for name in changed if name.startswith(untouched)] == []
    part1 = json.loads((ROOT / "fixture/lock.json").read_text(encoding="utf-8"))["tables"]
    assert all(part1[name] != value for name, value in changed.items())
