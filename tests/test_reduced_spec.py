import copy
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml

from rest_gauntlet.contracts import ALLOWED_PATHS, ReducedSpec, in_scope
from rest_gauntlet.spec import load, load_reduced_spec, reduce_document
from rest_gauntlet.spec.build import SOURCE_PATH, build
from rest_gauntlet.spec.reduce import iter_refs

# Changing this changes strategy A's prompt and the input to every other strategy.
OPENAPI_SHA256 = "f050a0f7d58d2a0273adff496ef955e399384c125a350de4654ab47a722d71a3"
LABELS_PATH = Path(__file__).parents[1] / "cases" / "operation-labels.yaml"


@pytest.fixture(scope="module")
def spec() -> ReducedSpec:
    return load_reduced_spec()


@pytest.fixture(scope="module")
def source() -> dict[str, Any]:
    document: dict[str, Any] = yaml.load(SOURCE_PATH.read_bytes(), Loader=yaml.CSafeLoader)
    return document


def test_committed_files_are_what_the_source_builds() -> None:
    built = build(SOURCE_PATH.read_bytes())
    assert built.openapi == load.OPENAPI_PATH.read_bytes()
    assert built.manifest == load.MANIFEST_PATH.read_bytes()
    assert hashlib.sha256(built.openapi).hexdigest() == OPENAPI_SHA256


def test_operations(spec: ReducedSpec) -> None:
    assert len(spec.operations) == 150
    assert Counter(op.tag for op in spec.operations) == {
        "order": 33,
        "part": 18,
        "company": 12,
        "stock": 11,
        "build": 7,
        "importer": 7,
        "user": 7,
        "report": 6,
        "pricing": 5,
        "bom": 4,
        "generic": 4,
        "parameter": 4,
        "selection": 4,
        "note": 3,
        "units": 3,
        "attachment": 2,
        "audit": 2,
        "barcode": 2,
        "contenttype": 2,
        "data-output": 2,
        "flags": 2,
        "label": 2,
        "notifications": 2,
        "plugins": 2,
        "project-code": 2,
        "currency": 1,
        "instance-info": 1,
    }
    assert len({op.operation_id for op in spec.operations}) == 150
    assert [op.path for op in spec.operations] == list(spec.document["paths"])


def test_every_get_in_scope_is_kept_unchanged(spec: ReducedSpec, source: dict[str, Any]) -> None:
    assert tuple(spec.document["paths"]) == ALLOWED_PATHS
    assert spec.document["paths"] == {
        path: {"get": source["paths"][path]["get"]} for path in ALLOWED_PATHS
    }


def test_the_scope_is_exact_for_every_path_in_the_source(source: dict[str, Any]) -> None:
    def real(path: str, item: dict[str, Any]) -> str:
        """The path as the server would accept it, with a value of each parameter's type."""
        parameters = [p for operation in item.values() for p in operation.get("parameters", [])]
        for p in parameters:
            if p.get("in") == "path":
                value = "7" if p["schema"]["type"] == "integer" else "some-key"
                value = "StockStatus" if p["name"] == "statusmodel" else value
                path = path.replace(f"{{{p['name']}}}", value)
        return path

    allowed = {path for path, item in source["paths"].items() if in_scope(real(path, item))}
    assert allowed == set(ALLOWED_PATHS)


@pytest.mark.parametrize(
    "path",
    [
        "/api/user/",
        "/api/user/10/",
        "/api/user/me/",
        "/api/user/me",
        "/api/user/me/profile/",
        "/api/plugins/settings",
        "/api/bom/x/",
        "/api/generic/status/PartStatus/",
        "/api/generic/status/stockstatus/",
        "/api/generic/status/StockStatusCode/",
    ],
)
def test_a_word_does_not_pass_for_a_record(path: str) -> None:
    assert not in_scope(path)


def test_every_operation_has_one_label(spec: ReducedSpec) -> None:
    labels = yaml.safe_load(LABELS_PATH.read_text(encoding="utf-8"))
    assert {label: len(ids) for label, ids in labels.items()} == {
        "relevant": 74,
        "lookalike": 40,
        "unrelated": 36,
    }
    listed = [id_ for ids in labels.values() for id_ in ids]
    assert sorted(listed) == sorted(op.operation_id for op in spec.operations)
    tags = {op.operation_id: op.tag for op in spec.operations}
    assert {tags[id_] for id_ in labels["relevant"]} == {"part", "stock", "order", "company"}


def test_path_parameters_are_declared(spec: ReducedSpec) -> None:
    for path, item in spec.document["paths"].items():
        declared = {p["name"] for p in item["get"].get("parameters", []) if p.get("in") == "path"}
        in_path = {part[1:-1] for part in path.split("/") if part.startswith("{")}
        assert declared == in_path, path


def test_references_resolve_and_nothing_is_unused(
    spec: ReducedSpec, source: dict[str, Any]
) -> None:
    components = spec.document["components"]
    defined = {
        f"#/components/{section}/{name}"
        for section, entries in components.items()
        for name in entries
        if section != "securitySchemes"
    }
    assert set(iter_refs(spec.document)) == defined
    for section, entries in components.items():
        for name, entry in entries.items():
            assert entry == source["components"][section][name]
    assert "requestBodies" not in components


def test_security_is_kept(spec: ReducedSpec, source: dict[str, Any]) -> None:
    schemes = spec.document["components"]["securitySchemes"]
    assert schemes == source["components"]["securitySchemes"]
    for item in spec.document["paths"].values():
        assert item["get"]["security"]
        assert all(name in schemes for option in item["get"]["security"] for name in option)


def test_compact_json_matches_document_and_hash(spec: ReducedSpec) -> None:
    assert json.loads(spec.compact_json) == spec.document
    assert "\n" not in spec.compact_json
    assert hashlib.sha256(spec.compact_json.encode()).hexdigest() == spec.sha256


def _small(ref: str) -> dict[str, Any]:
    return {
        "openapi": "3.0.3",
        "paths": {
            "/api/part/": {
                "get": {"operationId": "part_list", "schema": {"$ref": ref}},
                "post": {"schema": {"$ref": "#/components/schemas/Unused"}},
            },
            "/api/partner/": {"get": {"operationId": "outside"}},
        },
        "components": {
            "schemas": {
                "Unused": {},
                "Child": {"items": {"$ref": "#/components/schemas/Part"}},
                "Part": {"items": {"$ref": "#/components/schemas/Child"}},
            }
        },
    }


def test_reduction_follows_circular_references_and_leaves_its_input_alone() -> None:
    document = _small("#/components/schemas/Part")
    before = copy.deepcopy(document)
    reduced = reduce_document(document)
    assert list(reduced["paths"]) == ["/api/part/"]
    assert list(reduced["paths"]["/api/part/"]) == ["get"]
    assert list(reduced["components"]["schemas"]) == ["Child", "Part"]
    assert document == before


@pytest.mark.parametrize("ref", ["#/components/schemas/Missing", "other.yaml#/Part"])
def test_reduction_rejects_references_it_cannot_resolve(ref: str) -> None:
    with pytest.raises(ValueError, match="reference"):
        reduce_document(_small(ref))


def test_reduction_rejects_path_level_keys() -> None:
    document = _small("#/components/schemas/Part")
    document["paths"]["/api/part/"]["parameters"] = []
    with pytest.raises(ValueError, match="path-level"):
        reduce_document(document)


def test_build_rejects_a_changed_source() -> None:
    with pytest.raises(ValueError, match="SHA-256"):
        build(b"openapi: 3.0.3\n")


def test_load_rejects_a_changed_document(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    edited = tmp_path_factory.mktemp("spec") / "openapi.json"
    edited.write_bytes(load.OPENAPI_PATH.read_bytes() + b" ")
    monkeypatch.setattr(load, "OPENAPI_PATH", edited)
    with pytest.raises(ValueError, match="does not match"):
        load_reduced_spec()
