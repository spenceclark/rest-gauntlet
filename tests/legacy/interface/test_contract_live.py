"""The legacy contract against both copies: uv run pytest -m live tests/legacy/interface

Each check asks the same thing in both contracts and compares the answers. Reads only.
"""

import asyncio
import json
from typing import Any

import pytest
from live_paths import LivePaths, required_query
from test_live import EMPTY, KEY, SPEC, WIDE

from rest_gauntlet.contracts import ApiGateway, Query
from rest_gauntlet.legacy.facade import FacadeTrace, profile_gateways
from rest_gauntlet.legacy.interface import load_legacy_spec
from rest_gauntlet.legacy.interface.families import FAMILIES
from rest_gauntlet.legacy.interface.registry import Family, row_schema
from rest_gauntlet.legacy.profiles import ApiContract, Profile, Records

from .decode import SCHEMAS, Codes, decode, original

pytestmark = [
    pytest.mark.live,
    pytest.mark.parametrize("records", list(Records)),
]

# Other threads may be reading the same copy, and speed is not what is tested here.
MANY = WIDE.model_copy(
    update={"target_requests": 5000, "target_seconds": 600, "target_request_seconds": 30}
)
SIZE = 25
LABELS = {
    "StockItem": "/api/stock/status/",
    "TransferOrder": "/api/generic/status/TransferOrderStatus/",
}
FAMILY = {id_: family for family in FAMILIES for id_ in family.operations}
GETS = {
    op.operation_id: (op.path, SPEC.document["paths"][op.path]["get"]) for op in SPEC.operations
}
LISTS = [id_ for id_, (_, get) in GETS.items() if id_ in FAMILY and row_schema(get, SCHEMAS)[1]]
# InvenTree fails with a 500 on these, and then writes to the database.
BROKEN = {
    ("order_transfer_order_line_list", "has_pricing"),
    ("part_stocktake_list", "user"),
    ("stock_location_tree_list", "subcategories"),
}
# It groups parts by image in no fixed order, so the original's own pages overlap.
UNSTABLE = {"part_thumbs_list"}


def profile(contract: ApiContract, records: Records) -> Profile:
    return next(p for p in Profile if (p.contract, p.records) == (contract, records))


async def body(gateway: ApiGateway, path: str, query: Query) -> Any:
    response = await gateway.get(path, query)
    assert response.status_code == 200, (path, query, response.text)
    return json.loads(response.text)


def legacy_page(family: Family | None, limit: int, offset: int) -> dict[str, int | str]:
    if family and (pages := family.pages):
        assert offset % limit == 0
        return {pages.page: offset // limit + 1, pages.size: limit}
    return {"limit": limit, "offset": offset}


async def test_every_operation_round_trips(records: Records) -> None:
    traces: list[FacadeTrace] = []
    different, missing = [], set()
    seen: set[str] = set()
    codes: Codes = []
    labels: Codes = []
    async with (
        profile_gateways(profile(ApiContract.ORIGINAL, records), MANY)(KEY) as clean,
        profile_gateways(profile(ApiContract.LEGACY, records), MANY, trace=traces.append)(
            KEY
        ) as legacy,
    ):
        samples = LivePaths(clean)
        for id_, (template, get) in GETS.items():
            values = await samples.arguments(template)
            if values is None:
                missing.add(template)
                continue
            path, family = template.format(**values), FAMILY.get(id_)
            # Every optional detail, because embedded records have to agree too.
            details = [p["name"] for p in get.get("parameters", ()) if "detail" in p["name"]]
            row, paged = row_schema(get, SCHEMAS)
            there: dict[str, Any] = required_query(template) | dict.fromkeys(details, "true")
            here = {family.rename_query(n, row) if family else n: v for n, v in there.items()}
            for offset in (0, 20) if paged else (0,):
                if paged:
                    there |= {"limit": 20, "offset": offset}
                    here |= legacy_page(family, 20, offset)
                want, have = await body(clean, path, there), await body(legacy, path, here)
                if family is None and not traces[-1].applied:
                    # Nothing in it changed, so neither may its text.
                    assert traces[-1].upstream_bytes == traces[-1].public_bytes
                if original(want, template, labels) != decode(have, template, codes):
                    different.append((path, here))
                if paged:
                    assert want["count"] == have.get("total_rows", have.get("count"))
                seen.update(traces[-1].applied)
        for schema, path in LABELS.items():
            explained = {
                value["key"]: value["label"]
                for value in (await body(legacy, path, {}))["values"].values()
            }
            # The label of a code, looked up where the documentation says, is the original label.
            assert {explained[c] == label for s, c, label in labels if s == schema} == {True}
    assert different == []
    assert missing == {f"{path}{{id}}/" for path in EMPTY}
    assert [(s, c) for s, c, _ in codes] == [(s, c) for s, c, _ in labels]
    assert [trace.fault for trace in traces if trace.fault] == []
    assert seen == {
        *("sales.names", "sales.dates"),
        *("warehouse.names", "warehouse.ids", "warehouse.codes", "warehouse.pages"),
        *("production.names", "production.pages"),
    }


@pytest.mark.parametrize("id_", LISTS)
async def test_the_pages_join_up(id_: str, records: Records) -> None:
    """Every page in the usual order, or first, middle and last of a very long list. Then past the
    end, and the middle page in each other order that the contract offers."""
    (path, get), family = GETS[id_], FAMILY[id_]
    row, _ = row_schema(get, SCHEMAS)
    async with (
        profile_gateways(profile(ApiContract.ORIGINAL, records), MANY)(KEY) as clean,
        profile_gateways(profile(ApiContract.LEGACY, records), MANY)(KEY) as legacy,
    ):

        async def both(order: str | None, page: int) -> list[Any]:
            there = {"ordering": order} if order else {}
            here = {"ordering": family.rename_key(order, row)} if order else {}
            want, have = await asyncio.gather(
                body(clean, path, {**there, "limit": SIZE, "offset": page * SIZE}),
                body(legacy, path, {**here, **legacy_page(family, SIZE, page * SIZE)}),
            )
            rows: list[Any] = decode(have, path, [])
            assert rows == original(want, path, []), (order, page)
            return rows

        count = (await body(clean, path, {"limit": 1}))["count"]
        last = max(0, (count - 1) // SIZE)
        whole = count <= 1000
        pages = range(last + 1) if whole else (0, last // 2, last)
        found = await asyncio.gather(*(both(None, page) for page in pages))
        keys = [record.get("pk", record.get("image")) for rows in found for record in rows]
        assert len(set(keys)) == len(keys) or id_ in UNSTABLE
        assert not whole or len(keys) == count
        assert await both(None, last + 1) == []
        ordering: dict[str, Any] = next(
            (p["schema"] for p in get["parameters"] if p["name"] == "ordering"), {}
        )
        orders = [
            order
            for order in ordering.get("enum", ())
            if not order.startswith("-") and (id_, order) not in BROKEN
        ]
        await asyncio.gather(*(both(order, last // 2) for order in orders))


@pytest.mark.parametrize("id_", LISTS)
async def test_every_filter_selects_the_same_rows(id_: str, records: Records) -> None:
    (path, get), family = GETS[id_], FAMILY[id_]
    row, _ = row_schema(get, SCHEMAS)
    async with (
        profile_gateways(profile(ApiContract.ORIGINAL, records), MANY)(KEY) as clean,
        profile_gateways(profile(ApiContract.LEGACY, records), MANY)(KEY) as legacy,
    ):
        sample = (await body(clean, path, {"limit": 25}))["results"]
        for param in get["parameters"]:
            name, kind = param["name"], param["schema"]
            if name in ("limit", "offset", "ordering") or (id_, name) in BROKEN:
                continue
            values: list[str]
            if kind["type"] == "boolean":
                values = ["true", "false"]
            elif kind.get("format") == "date":
                values = ["2026-04-03"]
            else:
                found = (r[name] for r in sample if r.get(name) not in (None, ""))
                values = [str(next(found, "1"))]
            for value in values:
                public = value
                if family.day_first and kind.get("format") == "date":
                    public = "03/04/2026"
                want = await clean.get(path, {name: value, "limit": 5})
                have = await legacy.get(
                    path, {family.rename_query(name, row): public} | legacy_page(family, 5, 0)
                )
                assert have.status_code == want.status_code, (name, value, have.text)
                if want.status_code == 200:
                    before, after = json.loads(want.text), json.loads(have.text)
                    assert after.get("total_rows", after.get("count")) == before["count"], name
                    assert decode(after, path, []) == original(before, path, []), name


async def test_links_and_errors_use_the_public_names(records: Records) -> None:
    async with profile_gateways(profile(ApiContract.LEGACY, records), WIDE)(KEY) as legacy:
        first = await body(legacy, "/api/order/so/", {"enteredAfter": "03/04/2026", "limit": 7})
        query = first["next"].partition("?")[2]
        assert query == "enteredAfter=03%2F04%2F2026&limit=7&offset=7"
        link = first["next"].partition("/api/")[2].partition("?")[0]
        second = await body(
            legacy, f"/api/{link}", {"enteredAfter": "03/04/2026", "limit": 7, "offset": 7}
        )
        assert second["previous"].endswith("?enteredAfter=03%2F04%2F2026&limit=7")
        for path, query_, names in (
            ("/api/order/so/", {"accountRef": 999999, "limit": 1}, {"accountRef"}),
            ("/api/stock/", {"bin": "999999"}, {"bin"}),
            ("/api/stock/", {"consignee": "x"}, {"consignee"}),
            ("/api/part/999999/", {}, {"detail"}),
        ):
            response = await legacy.get(path, query_)
            if response.status_code == 200:
                continue
            assert response.status_code in (400, 404)
            assert set(json.loads(response.text)) == names, response.text


async def test_the_document_describes_the_responses(records: Records) -> None:
    """Every field that the legacy API sends is in its document, where the original's was."""
    spec = load_legacy_spec()
    schemas = spec.document["components"]["schemas"]
    unknown: set[tuple[str, str]] = set()
    async with profile_gateways(profile(ApiContract.LEGACY, records), WIDE)(KEY) as legacy:
        samples = LivePaths(legacy)
        for operation in spec.operations:
            if "{" in operation.path or operation.path in EMPTY:
                continue
            get = spec.document["paths"][operation.path]["get"]
            schema = get["responses"]["200"]["content"]["application/json"]["schema"]
            name = schema.get("$ref", "").rpartition("/")[2]
            if not name.startswith("Paginated"):
                continue
            size = "page_size" if "page_size" in schemas[name]["properties"] else "limit"
            found = await body(legacy, operation.path, {size: 1})
            unknown |= {(name, f) for f in found.keys() - schemas[name]["properties"].keys()}
            row = schemas[name]["properties"]["results"]["items"]["$ref"].rpartition("/")[2]
            for record in found["results"]:
                unknown |= {(row, f) for f in record.keys() - schemas[row]["properties"].keys()}
    assert samples is not None
    assert unknown == set()
