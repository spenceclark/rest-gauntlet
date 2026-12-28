"""A tiny in-memory API shaped like InvenTree: limit/offset pages, detail views and 404s."""

import hashlib
import json
from typing import Any

import httpx2

from rest_gauntlet.contracts import Operation, ReducedSpec

ORIGIN = "http://inventree.stub"

PARTS: list[dict[str, Any]] = [
    {"pk": 1, "name": "Widget", "IPN": "W-1", "active": True},
    {"pk": 2, "name": "Widget", "IPN": "W-2", "active": True},
    {"pk": 3, "name": "Bracket", "IPN": "B-1", "active": False},
]
STOCK: list[dict[str, Any]] = [
    {"pk": 10, "part": 1, "quantity": 5.0, "allocated": 2.0},
    {"pk": 11, "part": 1, "quantity": 7.0, "allocated": 0.0},
    {"pk": 12, "part": 3, "quantity": 1.0, "allocated": 0.0},
]
_COLLECTIONS = {"/api/part/": PARTS, "/api/stock/": STOCK}


def _text(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _handle(request: httpx2.Request) -> httpx2.Response:
    if request.method != "GET":
        return httpx2.Response(405, json={"detail": "Method not allowed."})
    path = request.url.path
    if path in _COLLECTIONS:
        params = dict(request.url.params)
        limit = int(params.pop("limit", 100))
        offset = int(params.pop("offset", 0))
        rows = [
            row
            for row in _COLLECTIONS[path]
            if all(_text(row[k]) == v for k, v in params.items() if k in row)
        ]
        end = offset + limit
        return httpx2.Response(
            200,
            json={
                "count": len(rows),
                "next": f"{ORIGIN}{path}?limit={limit}&offset={end}" if end < len(rows) else None,
                "previous": None,
                "results": rows[offset:end],
            },
        )
    for prefix, items in _COLLECTIONS.items():
        if path.startswith(prefix):
            for row in items:
                if path == f"{prefix}{row['pk']}/":
                    return httpx2.Response(200, json=row)
    return httpx2.Response(404, json={"detail": "Not found."})


def stub_api_transport() -> httpx2.MockTransport:
    """Pass to an httpx2 client with base_url=ORIGIN. Works for a real gateway too."""
    return httpx2.MockTransport(_handle)


def stub_spec() -> ReducedSpec:
    operations = (
        Operation(operation_id="part_list", path="/api/part/", tag="part"),
        Operation(operation_id="part_retrieve", path="/api/part/{id}/", tag="part"),
        Operation(operation_id="stock_list", path="/api/stock/", tag="stock"),
        Operation(operation_id="stock_retrieve", path="/api/stock/{id}/", tag="stock"),
    )

    def parameters(path: str) -> list[dict[str, Any]]:
        if "{id}" in path:
            return [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}]
        filters = ["limit", "offset", "part"] if "stock" in path else ["limit", "offset"]
        return [{"name": n, "in": "query", "schema": {"type": "integer"}} for n in filters]

    document: dict[str, Any] = {
        "openapi": "3.0.3",
        "info": {"title": "Stub inventory API", "version": "0"},
        "paths": {
            op.path: {
                "get": {
                    "operationId": op.operation_id,
                    "tags": [op.tag],
                    "parameters": parameters(op.path),
                    "responses": {"200": {"description": "OK"}},
                }
            }
            for op in operations
        },
    }
    compact = json.dumps(document, separators=(",", ":"))
    return ReducedSpec(
        document=document,
        compact_json=compact,
        operations=operations,
        sha256=hashlib.sha256(compact.encode()).hexdigest(),
    )
