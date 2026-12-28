import json
from dataclasses import replace
from pathlib import Path

import pytest

from rest_gauntlet.analysis.distractors import Catalogue, Kind, distractor_use, needed_distractors
from rest_gauntlet.contracts import (
    Answered,
    CaseKey,
    GatewayOutcome,
    ReferenceRequest,
    StrategyId,
    ToolCallRecord,
)
from rest_gauntlet.evaluation.keys import load_keys

from .synthetic import WRONG, case, event, record, study

ROOT = Path(__file__).parents[2]
LABELS = ROOT / "cases/operation-labels.yaml"
A, B = StrategyId.A, StrategyId.B


@pytest.fixture(scope="module")
def catalogue() -> Catalogue:
    return Catalogue.load(LABELS)


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/api/part/", Kind.RELEVANT),
        ("/api/part/12/", Kind.RELEVANT),
        ("/api/build/12/", Kind.LOOKALIKE),
        ("/api/build/12", Kind.LOOKALIKE),
        ("/api/user/me/roles/", Kind.UNRELATED),
        ("/api/stock/?limit=5", Kind.RELEVANT),
        ("/api/build/orders/", None),
        ("/api/user/me/", None),
        ("https://example.com/api/part/", None),
    ],
)
def test_a_path_finds_its_operation(catalogue: Catalogue, path: str, kind: Kind | None) -> None:
    assert catalogue.kind_of(path) is kind


def test_a_fixed_path_beats_a_placeholder(catalogue: Catalogue) -> None:
    for path, wanted in (
        ("/api/generic/status/custom/", "generic_status_custom_list"),
        ("/api/generic/status/StockStatus/", "generic_status_retrieve"),
    ):
        found = catalogue.operation_at(path)
        assert found is not None
        assert found.operation_id == wanted


def test_every_operation_finds_itself(catalogue: Catalogue) -> None:
    fill = {"id": "1", "entrypk": "2", "key": "k", "plugin": "p", "statusmodel": "StockStatus"}
    for operation in catalogue.operations:
        assert catalogue.operation_at(operation.path.format(**fill)) == operation


def test_a_needed_distractor_is_relevant_for_its_question_only(tmp_path: Path) -> None:
    path = tmp_path / "needed.json"
    path.write_text(json.dumps({"q1": ["build_list"]}))
    found = Catalogue.load(LABELS, path)
    assert found.kind_of("/api/build/", "q1") is Kind.RELEVANT
    assert found.kind_of("/api/build/7/", "q1") is Kind.RELEVANT
    assert found.kind_of("/api/build/line/", "q1") is Kind.LOOKALIKE
    assert found.kind_of("/api/build/", "q2") is Kind.LOOKALIKE
    assert found.kind_of_operation("build_retrieve", "q1") is Kind.RELEVANT


@pytest.mark.parametrize("name", ["part_list", "made_up"])
def test_only_distractors_can_be_needed(tmp_path: Path, name: str) -> None:
    path = tmp_path / "needed.json"
    path.write_text(json.dumps({"q1": [name]}))
    with pytest.raises(ValueError, match=name):
        Catalogue.load(LABELS, path)


def test_an_unlabelled_operation_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "labels.yaml"
    path.write_text(LABELS.read_text(encoding="utf-8").replace("  - build_list\n", ""))
    with pytest.raises(ValueError, match="label each operation"):
        Catalogue.load(path)


def test_needs_come_from_the_reference_route(catalogue: Catalogue) -> None:
    routes = {"q1": ["/api/part/", "/api/build/"], "q2": ["/api/part/3/"]}
    keys = [
        CaseKey(
            case_id=case_id,
            expected=Answered(value=1),
            reference_requests=tuple(ReferenceRequest(path=path) for path in paths),
        )
        for case_id, paths in routes.items()
    ]
    assert needed_distractors(keys, catalogue) == {"q1": ["build_list"]}


def test_only_dev_10_needs_one_among_the_development_questions(catalogue: Catalogue) -> None:
    keys = [k for name in ("dev", "dev-hard") for k in load_keys(ROOT / f"cases/{name}/keys.yaml")]
    assert needed_distractors(keys, catalogue) == {"dev-10": ["build_list"]}


def test_labels_changed_after_the_runs_are_refused(catalogue: Catalogue) -> None:
    data = study([case("q1")], [record("q1")])
    distractor_use(replace(data, labels=frozenset({catalogue.sha256})), catalogue)
    with pytest.raises(ValueError, match="fixed before these runs"):
        distractor_use(replace(data, labels=frozenset({"other"})), catalogue)


def test_use_is_counted_by_run_and_by_request(catalogue: Catalogue) -> None:
    denied = event(GatewayOutcome.DENIED, path="/api/made-up/")
    lookups = tuple(
        ToolCallRecord(name="get_operation", arguments=arguments)
        for arguments in ('{"operation_id": "bom_list"}', "not json", '["bom_list"]')
    )
    first = record("q1", WRONG, strategy=B, events=[event(path="/api/build/"), event(), denied])
    records = [
        first.model_copy(update={"tool_calls": lookups}),
        record("q2", strategy=B, events=[event()]),
        record("q1", events=[event(path="/api/report/asset/")] * 2),
    ]
    uses, groups = distractor_use(study([case("q1"), case("q2")], records), catalogue)
    a, b = uses
    assert (a.tried[Kind.UNRELATED], a.distractor_requests, a.opened) == (1, 2, None)
    assert (b.runs, b.tried_any, b.tried[Kind.LOOKALIKE], b.opened) == (2, 1, 1, 1)
    assert b.requests == {Kind.LOOKALIKE: 1, Kind.RELEVANT: 2, None: 1}
    assert [(g.strategy, g.tried, g.runs, g.passes) for g in groups] == [
        (A, True, 1, 1),
        (B, False, 1, 1),
        (B, True, 1, 0),
    ]
