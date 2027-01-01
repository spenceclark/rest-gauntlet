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
from rest_gauntlet.strategies.openapi import OpenApiReader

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
        if "page_size" not in after[name].get("properties", {}):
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
    """Also for a record inside another, which a response may have without being asked."""
    schemas = ORIGINAL.document["components"]["schemas"]
    dates, codes = set[str](), set[str]()
    for operation in ORIGINAL.operations:
        # Everything that is reachable, found from the references alone.
        names: set[str] = set()
        pending: list[Any] = [get(ORIGINAL, operation.path)["responses"]]
        while pending:
            for ref in iter_refs(pending.pop()):
                if (name := ref.rpartition("/")[2]) not in names:
                    names.add(name)
                    pending.append(schemas[name])
        description = get(LEGACY, operation.path).get("description", "")
        dated = any(
            field.get("format") == "date"
            for name in names & {*SALES.schemas}
            for field in schemas[name]["properties"].values()
        )
        coded = bool(names & {"StockItem", "TransferOrder"})
        assert ("DD/MM/YYYY" in description) == dated, operation.path
        assert ("is a code alone" in description) == coded, operation.path
        dates |= {operation.operation_id} if dated else set()
        codes |= {operation.operation_id} if coded else set()
    assert {"order_so_list", "order_so_allocation_list"} <= dates
    assert {"stock_list", "order_ro_line_list"} <= codes


def words(name: str) -> set[str]:
    return set(re.sub("([A-Z])", r"_\1", name).lower().split("_")) - {"date", "by", "to", "in"}


def test_every_name_that_lost_its_meaning_is_explained_to_a_generated_tool() -> None:
    """One rule for every field. If the new name keeps no word of the original, not even shortened,
    then a description says what it is, or a parameter of that name does, on the operations that
    return the record. Response schemas do not count, because generated tools do not show them."""
    plain = {"qty", "rec_id", "subcats"}
    schemas = ORIGINAL.document["components"]["schemas"]
    said: dict[tuple[str, str], list[bool]] = {}
    for family in FAMILIES:
        for operation in ORIGINAL.operations:
            row, _ = row_schema(get(ORIGINAL, operation.path), schemas)
            if operation.operation_id not in family.operations or row not in family.schemas:
                continue
            after = get(LEGACY, operation.path)
            stated = {p["name"] for p in after.get("parameters", ()) if p.get("description")}
            stated |= set(re.findall(r"\w+", after["description"]))
            for name in schemas[row]["properties"].keys() - family.coded.keys():
                new = family.rename(name, row)
                kept = any(
                    a.startswith(b) or b.startswith(a) for a in words(name) for b in words(new)
                )
                if (
                    new != name
                    and not kept
                    and new not in plain
                    and not new.endswith(("_ext", "etail"))
                ):
                    said.setdefault((row, new), []).append(new in stated)
    assert {("SalesOrder", "despatchDate"), ("StockItem", "counted"), ("Build", "due")} <= {*said}
    assert [field for field, where in said.items() if not any(where)] == []


def test_the_discovery_strategies_still_find_every_row_schema() -> None:
    """B, C and D document the renamed fields only through these."""
    before = OpenApiReader(ORIGINAL.document, ORIGINAL.operations)
    after = OpenApiReader(LEGACY.document, LEGACY.operations)
    for old, new in zip(ORIGINAL.operations, LEGACY.operations, strict=True):
        found = after.response_schemas(new.operation_id)
        assert found == before.response_schemas(old.operation_id)
        row, _ = row_schema(get(ORIGINAL, old.path), ORIGINAL.document["components"]["schemas"])
        assert row is None or row in found, old.path


async def test_the_model_sees_150_tools_with_their_own_names() -> None:
    _, tools = await definitions(LEGACY)
    names = [tool.name for tool in tools]
    assert len(names) == len(set(names)) == 150
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) for name in names)
    shown = {tool.name: tool.description or "" for tool in tools}
    assert "despatchDate: shipped" in shown["account_order_list"]
    assert "counted: date of the last stocktake" in shown["stock_get"]
    _, before = await definitions(ORIGINAL)
    sizes = [
        sum(len(json.dumps([t.name, t.description, t.parameters_json_schema])) for t in found)
        for found in (before, tools)
    ]
    # About as long as the original, so that the prompt's length is not what is compared.
    assert 0.9 < sizes[1] / sizes[0] < 1.1


def test_the_document_is_the_one_that_was_frozen() -> None:
    """Change it only on purpose, and never between runs that are compared."""
    assert LEGACY.sha256 == "4797200e875e113b4362397b1ef4e5b0eb89ec247b528dbc1164734e3a0e9214"
