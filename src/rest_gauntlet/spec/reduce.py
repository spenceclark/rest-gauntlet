"""Cuts an OpenAPI document down to the GET operations in scope and what they reference."""

import json
from collections.abc import Iterator, Mapping
from typing import Any

from rest_gauntlet.contracts import Operation

PATH_PREFIXES = ("/api/part/", "/api/stock/", "/api/order/", "/api/company/")

_COMPONENTS = "#/components/"


def iter_refs(node: Any) -> Iterator[str]:
    if isinstance(node, Mapping):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                yield value
            else:
                yield from iter_refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from iter_refs(item)


def _component_key(ref: str) -> tuple[str, str]:
    section, _, name = ref.removeprefix(_COMPONENTS).partition("/")
    if not ref.startswith(_COMPONENTS) or not name or "/" in name or "~" in name or "%" in name:
        raise ValueError(f"unsupported reference: {ref}")
    return section, name


def _referenced_components(
    paths: Mapping[str, Any], components: Mapping[str, Any]
) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    pending = [_component_key(ref) for ref in iter_refs(paths)]
    while pending:
        key = pending.pop()
        if key in found:
            continue
        section, name = key
        if name not in components.get(section, {}):
            raise ValueError(f"unresolved reference: {_COMPONENTS}{section}/{name}")
        found.add(key)
        pending.extend(_component_key(ref) for ref in iter_refs(components[section][name]))
    return found


def reduce_document(document: Mapping[str, Any]) -> dict[str, Any]:
    """Keep the source's order and wording, so the only change is what was removed."""
    # Any key besides an HTTP method, such as shared parameters, would need to be kept.
    methods = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
    paths: dict[str, Any] = {}
    for path, item in document["paths"].items():
        if path.startswith(PATH_PREFIXES) and "get" in item:
            if unexpected := set(item) - methods:
                raise ValueError(f"unsupported path-level keys on {path}: {sorted(unexpected)}")
            paths[path] = {"get": item["get"]}

    source = document["components"]
    found = _referenced_components(paths, source)
    components: dict[str, Any] = {}
    for section, entries in source.items():
        # Operations name security schemes instead of using $ref, so keep them all.
        kept = {
            name: entry
            for name, entry in entries.items()
            if section == "securitySchemes" or (section, name) in found
        }
        if kept:
            components[section] = kept
    return {**document, "paths": paths, "components": components}


def list_operations(document: Mapping[str, Any]) -> tuple[Operation, ...]:
    operations = []
    for path, item in document["paths"].items():
        (tag,) = item["get"]["tags"]
        operations.append(Operation(operation_id=item["get"]["operationId"], path=path, tag=tag))
    return tuple(operations)


def to_compact_json(document: Mapping[str, Any]) -> str:
    return json.dumps(document, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
