import copy
import hashlib
import json
from collections import Counter
from typing import Any

import pytest
import yaml

from rest_gauntlet.contracts import ALLOWED_PREFIXES, ReducedSpec
from rest_gauntlet.spec import load, load_reduced_spec, reduce_document
from rest_gauntlet.spec.build import SOURCE_PATH, build
from rest_gauntlet.spec.reduce import iter_refs

# Changing this changes strategy A's prompt and the input to every other strategy.
OPENAPI_SHA256 = "ed5f44e09f2f17b2591580c5455f8ac3b8e0d6b2036fc5dc7a0130be30850704"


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
    assert len(spec.operations) == 74
    assert Counter(op.tag for op in spec.operations) == {
        "order": 33,
        "part": 18,
        "company": 12,
        "stock": 11,
    }
    assert len({op.operation_id for op in spec.operations}) == 74
    assert [op.path for op in spec.operations] == list(spec.document["paths"])


def test_every_get_in_scope_is_kept_unchanged(spec: ReducedSpec, source: dict[str, Any]) -> None:
    assert spec.document["paths"] == {
        path: {"get": item["get"]}
        for path, item in source["paths"].items()
        if path.startswith(ALLOWED_PREFIXES) and "get" in item
    }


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
