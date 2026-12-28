"""Reads operations and schemas out of an OpenAPI document without changing them."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from rest_gauntlet.contracts import Operation

SCHEMA_PREFIX = "#/components/schemas/"


class OpenApiReader:
    """Every excerpt is copied whole, so extensions such as `x-semantic-type` are kept."""

    def __init__(self, document: Mapping[str, Any], operations: Sequence[Operation]) -> None:
        self.operations = tuple(operations)
        self._by_id = {op.operation_id: op for op in operations}
        self._paths: Mapping[str, Any] = document["paths"]
        self._schemas: Mapping[str, Any] = document.get("components", {}).get("schemas", {})

    def operation(self, operation_id: str) -> Operation:
        return self._by_id[operation_id]

    def get(self, operation_id: str) -> Mapping[str, Any]:
        item: Mapping[str, Any] = self._paths[self._by_id[operation_id].path]["get"]
        return item

    def schema(self, name: str) -> Mapping[str, Any]:
        schema: Mapping[str, Any] = self._schemas[name]
        return schema

    def response_schemas(self, operation_id: str) -> list[str]:
        """What a 200 response names, then the row schema if that is a page of rows."""
        names = list(_references(self.get(operation_id)["responses"]["200"]))
        for name in tuple(names):
            results = self.schema(name).get("properties", {}).get("results", {})
            names += _references(results)
        return list(dict.fromkeys(names))

    def operation_excerpt(self, operation_id: str) -> dict[str, Any]:
        path = self._by_id[operation_id].path
        names = self.response_schemas(operation_id)
        excerpt: dict[str, Any] = {"paths": {path: self._paths[path]}}
        return excerpt | (self._schema_excerpt(names) if names else {})

    def schema_excerpt(self, name: str) -> dict[str, Any]:
        """Raises KeyError for an unknown name."""
        return self._schema_excerpt([name])

    def _schema_excerpt(self, names: Sequence[str]) -> dict[str, Any]:
        """The named schemas, plus any plain value lists they refer to directly."""
        found = {name: self.schema(name) for name in names}
        for schema in tuple(found.values()):
            for name in _references(schema):
                if "enum" in self.schema(name):
                    found.setdefault(name, self.schema(name))
        return {"components": {"schemas": found}}


def _references(node: Any) -> Iterator[str]:
    if isinstance(node, Mapping):
        target = node.get("$ref")
        if isinstance(target, str) and target.startswith(SCHEMA_PREFIX):
            yield target.removeprefix(SCHEMA_PREFIX)
        for value in node.values():
            yield from _references(value)
    elif isinstance(node, list):
        for value in node:
            yield from _references(value)
