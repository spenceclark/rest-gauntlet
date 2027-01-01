"""The OpenAPI document of the legacy contract: the original one, changed as the registry says."""

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from rest_gauntlet.contracts import ReducedSpec
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.spec.reduce import list_operations, to_compact_json

from .families import FAMILIES
from .registry import PAGING, SCHEMA, Family, Pages, inside, operations, problems, row_schema

DAY_FIRST = "Dates are DD/MM/YYYY."


def load_legacy_spec(families: tuple[Family, ...] = FAMILIES) -> ReducedSpec:
    original = load_reduced_spec()
    if found := problems(families, original):
        raise ValueError("the legacy registry does not fit the API: " + "; ".join(found))
    document: dict[str, Any] = json.loads(original.compact_json)
    schemas = document["components"]["schemas"]
    for operation, (id_, before) in zip(original.operations, operations(original), strict=True):
        get = document["paths"][operation.path]["get"]
        if family := next((f for f in families if id_ in f.operations), None):
            _operation(get, family, before, schemas)
        if notes := _notes(before, families, original.document["components"]["schemas"]):
            get["description"] = " ".join([*filter(None, [get.get("description")]), *notes])
    # After the operations, which read the original fields.
    for family in families:
        for name in family.schemas:
            _schema(schemas[name], name, family)
    compact = to_compact_json(document)
    return ReducedSpec(
        document=document,
        compact_json=compact,
        operations=list_operations(document),
        sha256=hashlib.sha256(compact.encode()).hexdigest(),
    )


def operation_ids(families: tuple[Family, ...] = FAMILIES) -> dict[str, str]:
    """Legacy operation ID to the original one, for anything that is keyed by operation."""
    renamed = {id_: op.name for family in families for id_, op in family.operations.items()}
    original = load_reduced_spec().operations
    return {renamed.get(op.operation_id, op.operation_id): op.operation_id for op in original}


def _notes(
    before: Mapping[str, Any], families: tuple[Family, ...], schemas: Mapping[str, Any]
) -> list[str]:
    """What a response has in an older format, in the record itself or in one inside it.

    Generated tools show an operation's description and not its response schema.
    """
    reached = inside(row_schema(before, schemas)[0], schemas)
    notes: list[str] = []
    for family in families:
        fields = [
            (field, schema)
            for name in sorted(reached & {*family.schemas})
            for field, schema in schemas[name]["properties"].items()
        ]
        if family.day_first and any(schema.get("format") == "date" for _, schema in fields):
            notes.append(DAY_FIRST)
        notes += [note for label, note in family.coded.items() if label in dict(fields)]
    return notes


def _operation(
    get: dict[str, Any], family: Family, before: Mapping[str, Any], schemas: dict[str, Any]
) -> None:
    op = family.operations[before["operationId"]]
    row, paged = row_schema(before, schemas)
    get["operationId"] = op.name
    get["description"] = op.description
    fields = schemas[row]["properties"] if row in family.schemas else {}
    meanings = [
        f"{public}: {meaning}"
        for name, meaning in family.meanings.items()
        if name in fields
        and (public := family.rename(name, row)) != name
        and f"{public}:" not in op.description
    ]
    if meanings:
        get["description"] += f" {', '.join(meanings)}."

    params = []
    for param in get.get("parameters", []):
        name, schema = param["name"], param["schema"]
        if paged and family.pages and name in PAGING:
            if name == "limit":
                params += _page_params(family.pages)
            continue
        # A path keeps its placeholder.
        if param["in"] == "query":
            param["name"] = family.rename_query(name, row)
        if name == "search" and op.searches:
            param["description"] = f"Searches {op.searches}."
        elif name in family.descriptions:
            param["description"] = family.descriptions[name]
        if name == "ordering" and "enum" in schema:
            schema["enum"] = [family.rename_key(key, row) for key in schema["enum"]]
        if family.day_first and schema.get("format") == "date":
            del schema["format"]
            param["description"] = f"{param['description']} (DD/MM/YYYY)"
        params.append(param)
    if params:
        get["parameters"] = params
    if paged and family.pages:
        _envelope(get, family.pages, schemas)


def _page_params(pages: Pages) -> list[dict[str, Any]]:
    described = {
        pages.page: ("Page number. The first is 1.", 1),
        pages.size: (f"Rows per page, at most {pages.most}.", pages.default),
    }
    return [
        {
            "name": name,
            "required": False,
            "in": "query",
            "description": text,
            "schema": {"type": "integer", "default": default},
        }
        for name, (text, default) in described.items()
    ]


def _envelope(get: dict[str, Any], pages: Pages, schemas: dict[str, Any]) -> None:
    ref = get["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    page = schemas[ref.removeprefix(SCHEMA)]
    page["required"] = [pages.page, pages.size, pages.total, pages.rows]
    page["properties"] = {
        pages.page: {"type": "integer", "description": "The number of this page"},
        pages.size: {"type": "integer", "description": "The page size that was used"},
        pages.total: {"type": "integer", "description": "Rows on all pages together"},
        pages.rows: page["properties"]["results"],
    }


def _schema(schema: dict[str, Any], name: str, family: Family) -> None:
    properties = {}
    for field, value in schema["properties"].items():
        if field in family.coded:
            continue
        # Beside a bare reference, OpenAPI 3.0 ignores other keys.
        meaning = family.meanings.get(field)
        if meaning and family.rename(field, name) != field and "$ref" not in value:
            value.setdefault("description", meaning[0].upper() + meaning[1:])
        if family.day_first and value.get("format") == "date":
            del value["format"]
            value["description"] = f"{value.get('description', 'Date')} (DD/MM/YYYY)"
        elif family.writes_as_text(field, value):
            for key in ("format", "minimum", "maximum"):
                value.pop(key, None)
            value["type"] = "string"
        properties[family.rename(field, name)] = value
    schema["properties"] = properties
    if "required" in schema:
        kept = [field for field in schema["required"] if field not in family.coded]
        schema["required"] = [family.rename(field, name) for field in kept]
