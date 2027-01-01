"""What a contract change is, and the checks that the registry of them has to pass.

The registry is data, in `families.py`. The facade's translator and the legacy OpenAPI document are
both made from it, so they cannot disagree. A change belongs to a schema or an operation and never
to a question or a record: wherever a schema appears, listed, alone or embedded, it looks the same.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from rest_gauntlet.contracts import ReducedSpec

SCHEMA = "#/components/schemas/"
PAGING = ("limit", "offset")


@dataclass(frozen=True)
class Op:
    """One operation under its older name and description."""

    name: str
    description: str
    searches: str | None = None
    """What `search` looks in, in the family's own words."""


@dataclass(frozen=True)
class Pages:
    """One-based page numbers in place of limit and offset, and a wrapper of their own."""

    page: str
    size: str
    total: str
    rows: str
    default: int
    most: int
    """A larger size gives this many rows, and the response states the size that it used."""


@dataclass(frozen=True)
class Family:
    """The operations and schemas that one team changed."""

    id: str
    operations: Mapping[str, Op]
    schemas: tuple[str, ...]
    names: Mapping[str, str]
    """Original to public, for fields, parameters and sort keys alike."""
    exceptions: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    """Other names in one schema, and in the operations that return it."""
    filters: Mapping[str, str] = field(default_factory=dict)
    """Other names for query parameters. Some share a field's name but ask a yes-or-no question."""
    camel_case: bool = False
    """For every name that is not listed."""
    descriptions: Mapping[str, str] = field(default_factory=dict)
    """New parameter descriptions, by original name. The others keep their own."""
    meanings: Mapping[str, str] = field(default_factory=dict)
    """What a response field holds, by original name, if its new name does not say so and no
    parameter does either. Every operation that returns the field in its own record states it."""
    day_first: bool = False
    """Calendar dates are DD/MM/YYYY, in requests and responses. Times of day are unchanged."""
    text_ids: frozenset[str] = frozenset()
    """Identifiers that are written as strings. A text field of the same name is not one."""
    coded: Mapping[str, str] = field(default_factory=dict)
    """Labels that are left out, and what the documentation says instead."""
    pages: Pages | None = None

    def rename(self, name: str, schema: str | None) -> str:
        """`schema` is the one that holds the field, or that the operation returns."""
        special = self.exceptions.get(schema or "", {})
        if found := special.get(name) or self.names.get(name):
            return found
        if self.camel_case and "__" not in name:
            first, *rest = name.split("_")
            return first + "".join(word.capitalize() for word in rest)
        return name

    def writes_as_text(self, name: str, schema: Mapping[str, Any]) -> bool:
        return name in self.text_ids and schema.get("type") == "integer"

    def rename_query(self, name: str, schema: str | None) -> str:
        return self.filters.get(name) or self.rename(name, schema)

    def rename_key(self, key: str, schema: str | None) -> str:
        """A sort key, such as `-customer__name`."""
        sign = "-" if key.startswith("-") else ""
        first, *rest = key.removeprefix("-").split("__")
        return sign + "__".join([self.rename(first, schema), *rest])


def reference(node: Mapping[str, Any]) -> str | None:
    """The schema that a property or response refers to, directly or as `allOf`."""
    target = node.get("$ref") or next((n["$ref"] for n in node.get("allOf", ()) if "$ref" in n), "")
    return target.removeprefix(SCHEMA) or None


def operations(spec: ReducedSpec) -> Iterator[tuple[str, Mapping[str, Any]]]:
    for operation in spec.operations:
        yield operation.operation_id, spec.document["paths"][operation.path]["get"]


def row_schema(get: Mapping[str, Any], schemas: Mapping[str, Any]) -> tuple[str | None, bool]:
    """The schema of what an operation returns, or of each row, and whether it comes in pages."""
    content = get["responses"]["200"].get("content", {})
    schema = content.get("application/json", {}).get("schema", {})
    name = reference(schema["items"] if schema.get("type") == "array" else schema)
    if name and name.startswith("Paginated"):
        return reference(schemas[name]["properties"]["results"]["items"]), True
    return name, False


def inside(name: str | None, schemas: Mapping[str, Any]) -> set[str]:
    """The schema and every one that a record of it can contain."""
    found: set[str] = set()
    pending = [name]
    while pending:
        if (name := pending.pop()) is None or name in found:
            continue
        found.add(name)
        for value in schemas[name].get("properties", {}).values():
            pending.append(reference(value["items"] if value.get("type") == "array" else value))
    return found


def problems(families: tuple[Family, ...], spec: ReducedSpec) -> list[str]:
    """Everything that is wrong with the registry. Empty if it fits the original document."""
    found: list[str] = []
    schemas: Mapping[str, Any] = spec.document["components"]["schemas"]
    gets = dict(operations(spec))
    owners: dict[str, str] = {}

    def own(name: str, family: Family, known: Mapping[str, Any]) -> bool:
        if name in owners:
            found.append(f"{name} is in both {owners[name]} and {family.id}")
        owners[name] = family.id
        if name not in known:
            found.append(f"{family.id}: there is no {name}")
        return name in known

    def clashes(where: str, names: list[str]) -> None:
        found.extend(f"{where}: two things called {n}" for n in {*names} if names.count(n) > 1)

    for family in families:
        fields: dict[str, set[str]] = {}
        params: set[str] = set()
        for name in family.schemas:
            if own(name, family, schemas):
                fields[name] = set(schemas[name]["properties"])
                kept = [p for p in schemas[name]["properties"] if p not in family.coded]
                clashes(name, [family.rename(p, name) for p in kept])
        for id_ in family.operations:
            if not own(id_, family, gets):
                continue
            row, paged = row_schema(gets[id_], schemas)
            names = [p["name"] for p in gets[id_].get("parameters", ())]
            params.update(names)
            fields.setdefault(row or "", set()).update(names)
            public = [family.rename_query(n, row) for n in names]
            if family.pages and paged:
                public = [n for n in public if n not in PAGING]
                public += [family.pages.page, family.pages.size]
            clashes(id_, public)
        everywhere = set().union(*fields.values())
        for what, used, known in (
            ("name", family.names, everywhere),
            ("filter", family.filters, params),
            ("description", family.descriptions, params),
            ("identifier", family.text_ids, everywhere),
            ("label", family.coded, everywhere),
            ("meaning", family.meanings, everywhere),
            *((f"name in {s}", n, fields.get(s, set())) for s, n in family.exceptions.items()),
        ):
            found.extend(f"{family.id}: unused {what}: {n}" for n in used if n not in known)

    clashes("tools", [_tool(families, id_) for id_ in gets])
    return found


def _tool(families: tuple[Family, ...], id_: str) -> str:
    """FastMCP cuts a name at a double underscore."""
    family = next((f for f in families if id_ in f.operations), None)
    return (family.operations[id_].name if family else id_).split("__")[0]
