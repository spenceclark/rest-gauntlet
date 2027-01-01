"""The report against counts worked out by hand, and the demo."""

import csv
import json
import re
from collections.abc import Mapping
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest
from analysis.synthetic import usage

from rest_gauntlet.contracts import FinalAnswer, RunOutcome, StrategyId, ToolCallRecord
from rest_gauntlet.legacy import report
from rest_gauntlet.legacy.__main__ import main
from rest_gauntlet.legacy.analysis.chart import accuracy_chart
from rest_gauntlet.legacy.analysis.data import CellFiles, GradedStudy
from rest_gauntlet.legacy.analysis.estimates import (
    CLEAN,
    COMBINED,
    ENTERPRISE,
    Condition,
    Contrast,
    Estimate,
)
from rest_gauntlet.legacy.analysis.exposure import dropped_arguments, exposures, unmet
from rest_gauntlet.legacy.analysis.pairs import compare_models, flips
from rest_gauntlet.legacy.analysis.questions import paired_set, replay_set
from rest_gauntlet.legacy.analysis.review import KEY, SHEET, Cause, pick, read_causes, write_packet
from rest_gauntlet.legacy.analysis.usage import reconcile, usages
from rest_gauntlet.legacy.cases import Stratum
from rest_gauntlet.legacy.profiles import Profile
from rest_gauntlet.legacy.report import markdown, verdict, write_report
from rest_gauntlet.legacy.run_ledger import spend_by_record
from rest_gauntlet.legacy.study import study_directory

from .made_up import (
    DEV_SIZES,
    OTHER,
    Answers,
    cells,
    dev_set,
    expected_answers,
    graded,
    record,
    whole_set,
    write_set,
    write_study,
)


def failing(wrong: Mapping[tuple[str, str, str], set[int]]) -> Answers:
    """Right, except for these attempts by profile, model and question."""
    _, keys = dev_set()
    right = expected_answers(keys)

    def answer(
        profile: Profile, strategy: StrategyId, model: str, case_id: str, attempt: int
    ) -> FinalAnswer | RunOutcome | None:
        bad = attempt in wrong.get((profile, model, case_id), set())
        return OTHER if bad else right(profile, strategy, model, case_id, attempt)

    return answer


def study(wrong: Mapping[tuple[str, str, str], set[int]], **options: Any) -> GradedStudy:
    questions, keys = dev_set()
    return graded(questions, keys, cells(questions, failing(wrong), attempts=3, **options))


WRONG_RUNS = {
    ("enterprise", "direct", "both-0-focal"): {1, 2, 3},
    ("enterprise", "routed", "both-0-focal"): {1},
    ("enterprise", "routed", "records-0-control"): {1, 2},
    ("clean", "direct", "routine-0-focal"): {2},
}


def test_flips_are_counted_both_ways() -> None:
    found = flips(study(WRONG_RUNS).scores(), CLEAN, ENTERPRISE, "direct")
    assert (found.lost, found.gained, found.kept, found.failed) == (3, 1, 44, 0)


def test_one_model_against_the_other() -> None:
    made = study(WRONG_RUNS)
    found = compare_models(
        made.scores(), made.questions.questions, ENTERPRISE, ["direct", "routed"]
    )
    assert (found.both, found.first_only, found.second_only, found.neither) == (43, 2, 2, 1)
    assert found.gains == ("both-0",)
    assert found.losses == ("records-0",)
    once = compare_models(
        {a: s for a, s in made.scores().items() if a.number == 1},
        made.questions.questions,
        ENTERPRISE,
        ["direct", "routed"],
    )
    assert once.gains is None


def test_the_headline_and_its_parts() -> None:
    text = report._whole(study(WRONG_RUNS))
    assert text is not None
    # Eight scenarios. Enterprise loses (1/2 + 1/6) / 2 in one and 1/6 in another. Clean loses 1/12.
    expected = (-(Fraction(1, 2) + Fraction(1, 6)) / 2 - Fraction(1, 6) + Fraction(1, 12)) / 8
    assert text.find(COMBINED).difference == expected
    exposed = report._part(study(WRONG_RUNS), report._exposed)
    assert exposed is not None
    assert exposed.questions == 7


def test_the_sealed_design_has_32_focal_questions_outside_the_routine_stratum() -> None:
    questions, _ = whole_set(dict.fromkeys(Stratum, 8))
    assert sum(map(report._exposed, paired_set(questions).questions)) == 32


@pytest.mark.parametrize(
    ("interval", "text"),
    [
        ((-0.2, -0.01), "Accuracy fell."),
        ((0.01, 0.2), "Accuracy rose."),
        ((-0.05, 0.05), "No change of more than 5 points"),
        ((-0.06, 0.01), "Not settled"),
        (None, "too few independent scenarios"),
    ],
)
def test_the_wording_of_the_primary_result(interval: tuple[float, float] | None, text: str) -> None:
    zero = Fraction(0)
    found = Estimate(Contrast("x", {}), zero, interval, None, (zero, zero))
    assert text in verdict(found)


def test_every_table_is_in_the_report(tmp_path: Path) -> None:
    write_report(study(WRONG_RUNS), tmp_path, without=["both-0"])
    text = (tmp_path / "report.md").read_text("utf-8")
    for title in (
        "Clean to Enterprise",
        "Accuracy in the four profiles",
        "Interface and records (exploratory)",
        "Without the disputed pairs",
        "Parts of the questions (exploratory)",
        "Flips in both directions",
        "How attempts ended",
        "One model against the other",
        "Cost of each policy",
        "Time and load",
        "Research spend",
        "Models and prices",
    ):
        assert f"## {title}" in text
    assert "so nothing here is confirmatory" in text
    assert "| both-0-focal | both | focal | status | direct | 3/3 | 3/3 | 3/3 | 0/3 |" in text
    with (tmp_path / "attempts.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 16 * 4 * 2 * 3
    assert sum(row["ending"] == "wrong definite answer" for row in rows) == 7
    with pytest.raises(ValueError, match="no such pair"):
        markdown(study({}), [], ["nowhere"])


def test_the_report_is_the_same_each_time(tmp_path: Path) -> None:
    for name in ("one", "two"):
        write_report(study(WRONG_RUNS), tmp_path / name)
    for path in (tmp_path / "one").iterdir():
        assert path.read_bytes() == (tmp_path / "two" / path.name).read_bytes()


def test_cost_is_of_scored_attempts_and_spend_is_of_everything() -> None:
    questions, keys = dev_set()
    files = cells(questions, expected_answers(keys), models=["direct"])
    clean = files[Profile.CLEAN]
    first = clean.records[0]
    outage = record(Profile.CLEAN, first.key, RunOutcome.INFRASTRUCTURE_ERROR, record_id="outage")
    again = first.model_copy(
        update={"replaces": "outage", "usage": (usage(), usage(output_tokens=None))}
    )
    files[Profile.CLEAN] = CellFiles(clean.manifest, (outage, again, *clean.records[1:]))
    ids = [r.record_id for cell in files.values() for r in cell.records]
    journal = dict.fromkeys(ids, Decimal("0.003")) | {"cut-off": Decimal("0.5")}
    journal[again.record_id] = Decimal("0.103")  # The unknown request stands at 0.1.
    made = graded(questions, keys, files, journal=journal)
    cell = usages(made)[0]
    assert cell.condition == CLEAN
    assert cell.per_thousand == 3
    assert not cell.spend.complete
    assert cell.cell.scored == 16
    assert cell.cache_share == pytest.approx(10 / 11)
    found = reconcile(made)
    assert found.scored == Decimal("0.192")
    assert found.outages == Decimal("0.003")
    assert found.interrupted == Decimal("0.5")
    assert found.unexplained == Decimal("0.1")
    assert found.unknown_requests == 1
    text = markdown(made, usages(made))
    assert "≥ 3.00" in text
    assert "1 model requests have an unknown cost" in text


def test_missing_attempts_are_shown_with_bounds() -> None:
    questions, keys = dev_set()
    right = expected_answers(keys)

    def answer(*where: Any) -> FinalAnswer | RunOutcome | None:
        gone = where == (Profile.ENTERPRISE, StrategyId.E, "direct", "both-0-focal", 1)
        return None if gone else right(*where)

    made = graded(questions, keys, cells(questions, answer, attempts=2))
    text = markdown(made, usages(made))
    assert "**1 scheduled attempts never ran.**" in text
    assert "1 of 64 blocks are left out" in text
    assert "| −1.6 to 0.0 |" in text  # noqa: RUF001


def test_guidance_arms_are_compared_on_enterprise_only() -> None:
    questions, keys = dev_set()
    right = expected_answers(keys)
    b, c = StrategyId.B, StrategyId.C

    def answer(
        profile: Profile, strategy: StrategyId, model: str, case_id: str, attempt: int
    ) -> FinalAnswer | RunOutcome | None:
        if strategy is b and case_id.startswith("both"):
            return OTHER
        return right(profile, strategy, model, case_id, attempt)

    files = cells(
        questions,
        answer,
        models=["direct"],
        strategies={Profile.ENTERPRISE: (StrategyId.E, b, c)},
    )
    made = graded(questions, keys, files)
    assert Condition(Profile.ENTERPRISE, b) in made.conditions
    text = markdown(made, usages(made))
    assert "Skill (C − B) | +25.0" in text  # noqa: RUF001
    assert "Annotations" not in text
    # The arms have no part in the main result.
    assert "**0.0 points**" in text


def test_a_replay_is_labelled_and_has_no_pairs() -> None:
    questions, keys = whole_set(DEV_SIZES)
    asked = replay_set([p.case for p in questions])
    made = graded(asked, keys, cells(asked, expected_answers(keys)))
    text = markdown(made, usages(made))
    assert "**A replay of 16 of Part 1's questions, as development material.**" in text
    assert "Focal" not in text
    assert "Stratum:" not in text


def trace(case_id: str, **fields: Any) -> dict[str, Any]:
    known = {"key": {"case_id": case_id}, "status_code": 200, "upstream_path": "/api/part/"}
    return known | {"applied": [], "fault": None} | fields


def test_traces_show_exposure_and_faults() -> None:
    questions, keys = dev_set()
    traces = {
        Profile.LEGACY: [
            trace("both-0-focal", applied=["made-up-change"]),
            trace("both-0-focal", applied=["made-up-change"]),
            trace("both-1-focal", status_code=400, upstream_path=None),
            trace("both-1-focal", status_code=404),
            trace("both-1-focal", status_code=None, fault="broke"),
        ]
    }
    made = graded(questions, keys, cells(questions, expected_answers(keys)), traces=traces)
    found = next(e for e in exposures(made) if e.profile is Profile.LEGACY)
    assert (found.requests, found.refused, found.errors, found.faults) == (5, 1, 1, 1)
    assert found.questions == {"made-up-change": 1}
    assert "both-0-focal" not in unmet(made)
    assert unmet(made)["both-1-focal"] == ["made-up-change"]
    assert "must not be used until that is explained" in markdown(made, usages(made))


def test_an_argument_that_never_reached_the_api_is_found() -> None:
    questions, keys = dev_set()
    run = cells(questions, expected_answers(keys))[Profile.CLEAN].records[0]

    def dropped(arguments: dict[str, object], query: str, path: str = "/api/part/") -> set[str]:
        call = ToolCallRecord(name="part_list", arguments=json.dumps(arguments))
        event = run.gateway_events[0].model_copy(update={"query": query, "path": path})
        return dropped_arguments(
            run.model_copy(update={"tool_calls": (call,), "gateway_events": (event,)})
        )

    assert dropped({"customer": 4, "limit": 5}, "limit=5") == {"customer"}
    assert dropped({"id": 7}, "", "/api/part/7/") == set()
    assert dropped({"search": None}, "") == set()


def test_the_review_hides_the_model_and_keeps_what_was_filled_in(tmp_path: Path) -> None:
    made = study(WRONG_RUNS)
    folder = tmp_path / "review"
    count = write_packet(made, 2, folder)
    assert count == len(pick(made, 2)) == 5  # Only one attempt improved.
    for path in folder.iterdir():
        if path.name != KEY:
            assert not re.search("direct|routed|anthropic|alibaba", path.read_text("utf-8"))
    with pytest.raises(FileExistsError):
        write_packet(made, 2, folder)
    sheet = folder / SHEET
    lines = sheet.read_text("utf-8").splitlines()
    lines[1] = lines[1].removesuffix(",,") + ",missed pages,stopped at page 1"
    sheet.write_text("\n".join(lines) + "\n", "utf-8")
    causes, empty = read_causes(folder)
    assert empty == 4
    assert [cause for _, cause in causes] == [Cause.PAGES]
    write_report(made, tmp_path)
    assert "4 runs are still to be read" in (tmp_path / "report.md").read_text("utf-8")


def test_the_chart_is_valid_svg() -> None:
    chart = accuracy_chart("A & B", "x", ["One", "Two"], {"m": [Fraction(1, 2), None]})
    root = ElementTree.fromstring(chart)
    assert sum(element.tag.endswith("path") for element in root.iter()) == 1
    assert "50%" in chart


def test_from_files_to_report(tmp_path: Path) -> None:
    questions, keys = whole_set(DEV_SIZES)
    asked = paired_set(questions)
    files = cells(asked, expected_answers(keys))
    write_study(tmp_path, "s", files, {"cut-off": Decimal("0.25")})
    public, private = write_set(tmp_path, questions, keys)
    options = ["s", "--cases", str(public), "--home", str(tmp_path)]
    assert main(["grade", *options, "--keys", str(private)]) == 0
    models, prices = tmp_path / "models.toml", tmp_path / "prices.toml"
    models.write_text(_MODELS, "utf-8")
    prices.write_text(_PRICES, "utf-8")
    config = ["--models-file", str(models), "--prices", str(prices)]
    private.unlink()  # The report must not need it.
    assert main(["report", *options, *config, "--review", "1"]) == 0
    out = study_directory("s", tmp_path) / "report"
    assert "0.250" in (out / "report.md").read_text("utf-8")
    assert (out / "review" / SHEET).exists()
    assert spend_by_record("other", tmp_path) == {}


_MODELS = """
[[model]]
key = "direct"
family = "claude"
route = "anthropic"
model_id = "test-direct"
[[model]]
key = "routed"
family = "qwen"
route = "openrouter"
model_id = "test/routed"
upstream = "alibaba"
"""
_PRICES = """
[[price]]
route = "anthropic"
model_id = "test-direct"
source = "made up"
checked = 2026-01-01
rates = { input = 1, output = 10, cache_read = 0.1 }
[[price]]
route = "openrouter"
model_id = "test/routed"
upstream = "alibaba"
source = "made up"
checked = 2026-01-01
rates = { input = 1, output = 10, cache_read = 0.1 }
"""


def test_the_demo_gives_the_specs_four_grades(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert main(["demo", "--out", str(tmp_path)]) == 0
    shown = [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()]
    assert (
        "hasty-agent correct answer correct answer wrong definite answer wrong definite answer"
        in shown
    )
    assert (
        "careful-agent correct answer correct answer correct unavailability correct unavailability"
        in shown
    )
    assert (
        shown.count("hasty-agent correct answer correct answer correct answer correct answer") == 1
    )
    assert (tmp_path / "accuracy.svg").exists()
