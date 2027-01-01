"""Reads a legacy response back into the original one, from the registry, for the round trips.

It uses the registry's names and nothing of the translator. The examples in test_translate.py are
written out by hand, so that a mistake in the registry itself also shows.
"""

from typing import Any

from rest_gauntlet.legacy.interface.families import FAMILIES
from rest_gauntlet.legacy.interface.registry import reference, row_schema
from rest_gauntlet.spec import load_reduced_spec

SPEC = load_reduced_spec()
SCHEMAS = SPEC.document["components"]["schemas"]
OWNERS = {name: family for family in FAMILIES for name in family.schemas}
# Everything that was left out, as (schema, field), and the codes that stand for it.
type Codes = list[tuple[str, Any, Any]]


def decode(body: Any, path: str, codes: Codes) -> Any:
    """The rows, or the one record. `codes` gets what has to be looked up to find each label."""
    row, paged = row_schema(SPEC.document["paths"][path]["get"], SCHEMAS)
    if paged:
        body = body["rows"] if "rows" in body else body["results"]
    return _decode(body, row, codes)


def _decode(value: Any, schema: str | None, codes: Codes) -> Any:
    if isinstance(value, list):
        return [_decode(item, schema, codes) for item in value]
    properties = SCHEMAS[schema].get("properties") if schema else None
    if not isinstance(value, dict) or properties is None:
        return value
    family = OWNERS.get(schema or "")
    names = {
        family.rename(name, schema) if family else name: name
        for name in properties
        if not (family and name in family.coded)
    }
    found = {}
    for public, item in value.items():
        name = names.get(public, public)
        field = properties.get(name, {})
        if family and item is not None:
            if family.day_first and field.get("format") == "date":
                day, month, year = item.split("/")
                item = f"{year}-{month}-{day}"
            elif name in family.text_ids and field.get("type") == "integer":
                assert isinstance(item, str)
                item = int(item)
        inner = reference(field["items"] if field.get("type") == "array" else field)
        found[name] = _decode(item, inner, codes)
    if family and family.coded and "status" in found:
        codes.append((schema or "", found["status_custom_key"] or found["status"], None))
    return found


def without_labels(value: Any, schema: str | None, codes: Codes) -> Any:
    """The original, less the labels that the legacy contract leaves out."""
    if isinstance(value, list):
        return [without_labels(item, schema, codes) for item in value]
    properties = SCHEMAS[schema].get("properties") if schema else None
    if not isinstance(value, dict) or properties is None:
        return value
    family = OWNERS.get(schema or "")
    found = {}
    for name, item in value.items():
        if family and name in family.coded:
            codes.append((schema or "", value["status_custom_key"] or value["status"], item))
            continue
        field = properties.get(name, {})
        inner = reference(field["items"] if field.get("type") == "array" else field)
        found[name] = without_labels(item, inner, codes)
    return found


def original(body: Any, path: str, codes: Codes) -> Any:
    row, paged = row_schema(SPEC.document["paths"][path]["get"], SCHEMAS)
    return without_labels(body["results"] if paged else body, row, codes)
