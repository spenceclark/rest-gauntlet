"""The legacy OpenAPI document, and the tools that a model sees."""

import dataclasses
import json
import re
from typing import Any

import pytest
from test_strategy_e import definitions

from rest_gauntlet.legacy.contract import load_contract_spec, load_translator
from rest_gauntlet.legacy.interface import LegacyTranslator, load_legacy_spec, operation_ids
from rest_gauntlet.legacy.interface.families import FAMILIES, PRODUCTION, SALES, WAREHOUSE
from rest_gauntlet.legacy.interface.registry import problems, row_schema
from rest_gauntlet.legacy.profiles import ApiContract
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.spec.reduce import iter_refs

ORIGINAL, LEGACY = load_reduced_spec(), load_legacy_spec()
CHANGED = {id_ for family in FAMILIES for id_ in family.operations}


def get(spec: Any, path: str) -> dict[str, Any]:
    found: dict[str, Any] = spec.document["paths"][path]["get"]
    return found


def test_the_registry_fits_the_original_document() -> None:
    assert problems(FAMILIES, ORIGINAL) == []


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"names": {"nothing": "x"}}, "sales: unused name: nothing"),
        ({"names": {"customer": "part"}}, "two things called part"),
        ({"schemas": ("Nothing",)}, "sales: there is no Nothing"),
        ({"schemas": WAREHOUSE.schemas}, "StockItem is in both"),
    ],
)
def test_a_registry_that_does_not_fit_is_refused(change: dict[str, Any], problem: str) -> None:
    broken = (dataclasses.replace(SALES, **change), WAREHOUSE, PRODUCTION)
    with pytest.raises(ValueError, match=problem):
        load_legacy_spec(broken)


def test_the_contract_seam_finds_both_parts() -> None:
    assert isinstance(load_translator(ApiContract.LEGACY), LegacyTranslator)
    assert load_contract_spec(ApiContract.LEGACY).sha256 == LEGACY.sha256


def test_the_operations_are_the_same_150_paths() -> None:
    assert [op.path for op in LEGACY.operations] == [op.path for op in ORIGINAL.operations]
    assert [op.tag for op in LEGACY.operations] == [op.tag for op in ORIGINAL.operations]
    ids = operation_ids()
    assert [ids[op.operation_id] for op in LEGACY.operations] == [
        op.operation_id for op in ORIGINAL.operations
    ]


def test_what_nobody_changed_is_the_same() -> None:
    for operation in ORIGINAL.operations:
        if operation.operation_id not in CHANGED:
            assert get(LEGACY, operation.path) == get(ORIGINAL, operation.path)
    mine = {name for family in FAMILIES for name in family.schemas}
    before, after = (spec.document["components"]["schemas"] for spec in (ORIGINAL, LEGACY))
    assert before.keys() == after.keys()
    for name in before.keys() - mine:
        if "rows" not in after[name].get("properties", {}):
            assert before[name] == after[name]


def test_every_reference_resolves() -> None:
    schemas = LEGACY.document["components"]["schemas"]
    assert {ref.rpartition("/")[2] for ref in iter_refs(LEGACY.document)} <= schemas.keys()
    for schema in schemas.values():
        assert set(schema.get("required", ())) <= schema.get("properties", {}).keys()


def test_no_old_name_is_left_in_what_a_changed_operation_says() -> None:
    """Names with an underscore only. The others are also ordinary words."""
    schemas = ORIGINAL.document["components"]["schemas"]
    for family in FAMILIES:
        for operation in ORIGINAL.operations:
            if operation.operation_id not in family.operations:
                continue
            before = get(ORIGINAL, operation.path)
            row, _ = row_schema(before, schemas)
            names = {p["name"] for p in before.get("parameters", ()) if p["in"] == "query"}
            names |= set(schemas[row]["properties"] if row in family.schemas else ())
            kept = {family.rename_query(n, row) for n in names} | {
                family.rename(n, row) for n in names
            }
            old = {n for n in names if "_" in n} - kept
            after = get(LEGACY, operation.path)
            said = json.dumps([after["description"], after.get("parameters")])
            assert not old & set(re.findall(r"\w+", said)), operation.path


def test_every_changed_format_is_stated_where_a_generated_tool_shows_it() -> None:
    for operation in LEGACY.operations:
        item = get(LEGACY, operation.path)
        row, _ = row_schema(
            get(ORIGINAL, operation.path), ORIGINAL.document["components"]["schemas"]
        )
        fields = ORIGINAL.document["components"]["schemas"].get(row, {}).get("properties", {})
        dated = any(field.get("format") == "date" for field in fields.values())
        if row in SALES.schemas and dated:
            assert "DD/MM/YYYY" in item["description"]
        if row in WAREHOUSE.schemas and "status_text" in fields:
            assert "codes" in item["description"]


async def test_the_model_sees_150_tools_with_their_own_names() -> None:
    _, tools = await definitions(LEGACY)
    names = [tool.name for tool in tools]
    assert len(names) == len(set(names)) == 150
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) for name in names)
    _, before = await definitions(ORIGINAL)
    sizes = [
        sum(len(json.dumps([t.name, t.description, t.parameters_json_schema])) for t in found)
        for found in (before, tools)
    ]
    # About as long as the original, so that the prompt's length is not what is compared.
    assert 0.9 < sizes[1] / sizes[0] < 1.1


def test_the_document_is_the_one_that_was_frozen() -> None:
    """Change it only on purpose, and never between runs that are compared."""
    assert LEGACY.sha256 == "954415857f70b6fb3358f3f10d5ea5b12b6469423b7538bf1c44cb871da58cbd"
