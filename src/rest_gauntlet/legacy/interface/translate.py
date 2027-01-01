"""Translates one request and its response, as the registry says. No I/O, and no second request."""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, NoReturn

import httpx2

from rest_gauntlet.contracts import ReducedSpec
from rest_gauntlet.spec import load_reduced_spec

from ..contract import InvalidRequest, PublicBody, UpstreamRequest
from .families import FAMILIES
from .registry import PAGING, Family, Pages, operations, reference, row_schema
from .values import day_first, from_day_first


@dataclass
class _Field:
    name: str
    hidden: bool = False
    write: Callable[[Any], Any] | None = None
    change: str = ""
    """The ID of the change that `write` makes, for the trace."""
    inner: _Object | None = None


@dataclass
class _Object:
    """How to write one schema. `family` is None if only something inside it changes."""

    family: str | None
    fields: dict[str, _Field] = field(default_factory=dict)


@dataclass(frozen=True)
class _Operation:
    path: re.Pattern[str]
    family: Family | None
    queries: Mapping[str, Mapping[str, Any]]
    """Query parameters, by original name."""
    row: str | None
    body: _Object | None
    paged: bool

    @property
    def pages(self) -> Pages | None:
        return self.family.pages if self.family and self.paged else None

    def public(self, name: str) -> str:
        return self.family.rename_query(name, self.row) if self.family else name


class LegacyTranslator:
    def __init__(
        self, families: tuple[Family, ...] = FAMILIES, spec: ReducedSpec | None = None
    ) -> None:
        spec = spec or load_reduced_spec()
        self._schemas: Mapping[str, Any] = spec.document["components"]["schemas"]
        self._owners = {name: family for family in families for name in family.schemas}
        self._objects: dict[str, _Object] = {}
        self._operations = []
        for operation, (id_, get) in zip(spec.operations, operations(spec), strict=True):
            row, paged = row_schema(get, self._schemas)
            self._operations.append(
                _Operation(
                    path=_pattern(operation.path),
                    family=next((f for f in families if id_ in f.operations), None),
                    queries={
                        p["name"]: p["schema"]
                        for p in get.get("parameters", ())
                        if p["in"] == "query"
                    },
                    row=row,
                    body=self._object(row) if row and self._changes(row) else None,
                    paged=paged,
                )
            )

    # Requests

    def request(self, path: str, params: httpx2.QueryParams) -> UpstreamRequest:
        operation = self._operation(path)
        if operation is None or operation.family is None:
            return UpstreamRequest(path, params)
        family, pages = operation.family, operation.pages
        names = {
            operation.public(name): name
            for name in operation.queries
            if not (pages and name in PAGING)
        }
        applied: set[str] = set()
        sent: list[tuple[str, str | int | float | bool | None]] = []
        for public, value in params.multi_items():
            if pages and public in (pages.page, pages.size):
                continue
            if public not in names:
                _refuse(public, "Unknown parameter.")
            name = names[public]
            if name != public:
                applied.add(f"{family.id}.names")
            if name == "ordering":
                value = _ordering(operation, public, value)
            elif family.day_first and operation.queries[name].get("format") == "date" and value:
                applied.add(f"{family.id}.dates")
                value = _date(public, value)
            sent.append((name, value))
        if pages:
            size = _whole(params, pages.size, pages.default)
            if size > pages.most:
                size = pages.most
                applied.add(f"{family.id}.page-limit")
            page = _whole(params, pages.page, 1)
            sent += [("limit", str(size)), ("offset", str((page - 1) * size))]
            applied.add(f"{family.id}.pages")
        return UpstreamRequest(path, httpx2.QueryParams(sent), tuple(sorted(applied)))

    # Responses

    def body(
        self, path: str, params: httpx2.QueryParams, status_code: int, text: str
    ) -> PublicBody:
        operation = self._operation(path)
        if operation is None or (operation.family is None and operation.body is None):
            return PublicBody(text)
        try:
            body = json.loads(text)
        except ValueError, RecursionError:
            return PublicBody(text)
        if status_code != 200:
            # InvenTree lists what is wrong under the name of each parameter.
            if 400 <= status_code < 500 and isinstance(body, dict):
                renamed = {operation.public(name): value for name, value in body.items()}
                return PublicBody(_dump(renamed))
            return PublicBody(text)
        applied: set[str] = set()
        if operation.paged and isinstance(body, dict):
            body = _page(operation, params, body, applied)
        elif operation.body:
            body = _write(operation.body, body, applied)
        return PublicBody(_dump(body), tuple(sorted(applied)))

    # Setting up

    def _operation(self, path: str) -> _Operation | None:
        return next((o for o in self._operations if o.path.fullmatch(path)), None)

    def _inside(self, schema: Mapping[str, Any]) -> str | None:
        """The schema of the objects in a field, if it holds any."""
        name = reference(schema["items"] if schema.get("type") == "array" else schema)
        return name if name and "properties" in self._schemas[name] else None

    def _changes(self, name: str, seen: frozenset[str] = frozenset()) -> bool:
        """Whether this schema, or one inside it, belongs to a family."""
        if name in self._owners:
            return True
        inside = {self._inside(p) for p in self._schemas[name].get("properties", {}).values()}
        return any(self._changes(n, seen | {name}) for n in inside if n and n not in seen)

    def _object(self, name: str) -> _Object:
        if name in self._objects:
            return self._objects[name]
        family = self._owners.get(name)
        # Kept before it is filled, because a schema can contain itself.
        made = self._objects[name] = _Object(family.id if family else None)
        for original, schema in self._schemas[name].get("properties", {}).items():
            inside = self._inside(schema)
            one = _Field(original)
            if inside and self._changes(inside):
                one.inner = self._object(inside)
            if family:
                one.name = family.rename(original, name)
                one.hidden = original in family.coded
                if family.day_first and schema.get("format") == "date":
                    one.write, one.change = day_first, f"{family.id}.dates"
                elif family.writes_as_text(original, schema):
                    one.write, one.change = str, f"{family.id}.ids"
            made.fields[original] = one
        return made


def _page(
    operation: _Operation, params: httpx2.QueryParams, body: dict[str, Any], applied: set[str]
) -> dict[str, Any]:
    rows = body["results"]
    if operation.body:
        rows = _write(operation.body, rows, applied)
    if pages := operation.pages:
        return {
            pages.page: _whole(params, pages.page, 1),
            pages.size: min(_whole(params, pages.size, pages.default), pages.most),
            pages.total: body["count"],
            pages.rows: rows,
        }
    links = {name: _link(body[name], params) for name in ("next", "previous")}
    return {**body, **links, "results": rows}


def _write(node: _Object, value: Any, applied: set[str]) -> Any:
    if isinstance(value, list):
        return [_write(node, item, applied) for item in value]
    if not isinstance(value, dict):
        return value
    if node.family:
        applied.add(f"{node.family}.names")
    written = {}
    for name, item in value.items():
        one = node.fields.get(name)
        if one is None:
            # The server sends a few fields that its schema does not have.
            written[name] = item
        elif one.hidden:
            applied.add(f"{node.family}.codes")
        elif item is None:
            written[one.name] = None
        else:
            if one.write:
                item = one.write(item)
                applied.add(one.change)
            written[one.name] = _write(one.inner, item, applied) if one.inner else item
    return written


def _pattern(template: str) -> re.Pattern[str]:
    """Loose about IDs, because the gateway has already checked what they may be."""
    pattern = re.sub(r"\{(id|entrypk)\}", "[0-9]+", template)
    pattern = re.sub(r"\{\w+\}", "[^/]+", pattern)
    return re.compile(f"{pattern}?" if template.endswith("}/") else pattern)


def _date(public: str, value: str) -> str:
    try:
        return from_day_first(value)
    except ValueError:
        _refuse(public, "Enter a valid date as DD/MM/YYYY.")


def _ordering(operation: _Operation, public: str, value: str) -> str:
    assert operation.family is not None
    known = operation.queries["ordering"].get("enum")
    if known is None:
        return value
    keys = {operation.family.rename_key(key, operation.row): key for key in known}
    try:
        return ",".join(keys[key.strip()] for key in value.split(",") if key.strip())
    except KeyError as error:
        _refuse(public, f"Cannot sort by {error.args[0]}.")


def _whole(params: httpx2.QueryParams, name: str, default: int) -> int:
    """A whole number from 1."""
    value = params.get(name)
    if not value:
        return default
    if not re.fullmatch(r"[0-9]{1,9}", value) or int(value) < 1:
        _refuse(name, "Enter a whole number, from 1.")
    return int(value)


def _link(link: str | None, params: httpx2.QueryParams) -> str | None:
    """The public request again, at the place that the API's own link points to."""
    if link is None:
        return None
    url = httpx2.URL(link)
    rest = [(name, value) for name, value in params.multi_items() if name not in PAGING]
    place = [(name, url.params[name]) for name in PAGING if name in url.params]
    return str(url.copy_with(params=httpx2.QueryParams([*rest, *place])))


def _refuse(name: str, message: str) -> NoReturn:
    """Laid out as InvenTree does."""
    raise InvalidRequest(400, _dump({name: [message]}))


def _dump(value: Any) -> str:
    """As InvenTree writes JSON, so that a number keeps its spelling."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
