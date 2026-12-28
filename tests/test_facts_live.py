"""One behaviour test per fact, against the running fixture: uv run pytest -m live

Each compares API responses with SQL or with other responses. None contains an expected value from
the dataset. Reads only.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from typing import Any

import httpx2
import pytest
from test_live import HOME, ORIGIN, query_database, secret

from rest_gauntlet.facts import load_facts
from rest_gauntlet.spec import load_reduced_spec

pytestmark = pytest.mark.live

REGISTER = load_facts()
CHECKOUT = HOME / "src" / "inventree"
PROBES: dict[str, Callable[[Api], None]] = {}

IN_STOCK = """s.quantity > 0 and s.sales_order_id is null and s.belongs_to_id is null
    and s.customer_id is null and s.consumed_by_id is null and not s.is_building
    and s.status in (10, 50, 55, 85) and not coalesce(
        (select l.exclude_from_stock from stock_stocklocation l where l.id = s.location_id),
        false)"""
OPEN = {"po": (10, 20, 25), "so": (10, 15, 20, 25), "ro": (10, 20, 25), "transfer": (10, 20, 25)}
TABLES = {
    "po": ("/api/order/po/", "order_purchaseorder"),
    "so": ("/api/order/so/", "order_salesorder"),
    "ro": ("/api/order/ro/", "order_returnorder"),
    "transfer": ("/api/order/transfer-order/", "order_transferorder"),
}


class Api:
    def __init__(self, client: httpx2.Client) -> None:
        self._client = client

    def get(self, path: str, **query: Any) -> Any:
        response = self._client.get(path, params=query)
        response.raise_for_status()
        return response.json()

    def count(self, path: str, **query: Any) -> int:
        found = self.get(path, limit=1, **query)["count"]
        assert isinstance(found, int)
        return found

    @cache  # noqa: B019 - one object for the whole module
    def all(self, path: str) -> list[dict[str, Any]]:
        page = self.get(path, limit=10_000)
        assert page["next"] is None
        assert page["results"]
        rows: list[dict[str, Any]] = page["results"]
        return rows


@pytest.fixture(scope="module")
def api() -> Iterator[Api]:
    headers = {"Authorization": f"Token {secret('api.json', 'api_token')}"}
    with httpx2.Client(base_url=ORIGIN, headers=headers, timeout=60) as client:
        yield Api(client)


def rows(sql: str) -> list[Any]:
    found = query_database(f"select coalesce(json_agg(r), '[]') from ({sql}) r")
    assert isinstance(found, list)
    return found


def one(sql: str) -> Any:
    """The only column of the only row. Fails if there is no row."""
    (row,) = rows(sql)
    (value,) = row.values()
    assert value is not None
    return value


def probe(function: Callable[[Api], None]) -> Callable[[Api], None]:
    PROBES[function.__name__.replace("_", "-")] = function
    return function


@pytest.mark.parametrize("fact_id", REGISTER.ids)
def test_the_server_behaves_as_the_fact_says(fact_id: str, api: Api) -> None:
    PROBES[fact_id](api)


def test_the_checkout_is_the_pinned_commit() -> None:
    head = (CHECKOUT / ".git" / "HEAD").read_text().strip()
    assert head == REGISTER.inventree_commit


@pytest.mark.parametrize("fact", REGISTER.facts, ids=lambda fact: fact.id)
def test_the_quote_is_in_the_pinned_source(fact: Any) -> None:
    text = Path(CHECKOUT / fact.source.path).read_text(encoding="utf-8")
    assert fact.source.quote in text


# Identifiers


@probe
def purchase_line_part_ids(api: Api) -> None:
    joined = {
        r["id"]: (r["part_id"], r["internal"])
        for r in rows(
            "select l.id, l.part_id, s.part_id as internal from order_purchaseorderlineitem l"
            " join part_supplierpart s on s.id = l.part_id"
        )
    }
    lines = [line for line in api.all("/api/order/po-line/") if line["part"] is not None]
    assert {line["pk"]: (line["part"], line["internal_part"]) for line in lines} == joined
    # A number that is both a supplier part and another internal part tells the filters apart.
    number = one(
        "select s.id from part_supplierpart s"
        " join order_purchaseorderlineitem l on l.part_id = s.id"
        " join part_part p on p.id = s.id and p.purchaseable where s.part_id <> s.id"
        " and exists (select 1 from order_purchaseorderlineitem m join part_supplierpart t"
        " on t.id = m.part_id where t.part_id = s.id) order by s.id limit 1"
    )
    by_supplier_part = sum(part == number for part, _ in joined.values())
    by_internal_part = sum(internal == number for _, internal in joined.values())
    assert by_supplier_part != by_internal_part
    assert api.count("/api/order/po-line/", part=number) == by_supplier_part
    assert api.count("/api/order/po-line/", base_part=number) == by_internal_part


@probe
def purchase_order_part_filters(api: Api) -> None:
    orders = rows(
        "select distinct l.order_id, l.part_id, s.part_id as internal"
        " from order_purchaseorderlineitem l join part_supplierpart s on s.id = l.part_id"
    )
    both = {r["part_id"] for r in orders} & {r["internal"] for r in orders}
    differing = 0
    for number in sorted(both)[:10]:
        supplier = len({r["order_id"] for r in orders if r["part_id"] == number})
        internal = len({r["order_id"] for r in orders if r["internal"] == number})
        differing += supplier != internal
        assert api.count("/api/order/po/", part=number) == internal
        assert api.count("/api/order/po/", supplier_part=number) == supplier
    assert differing


@probe
def price_break_part_ids(api: Api) -> None:
    breaks = rows(
        "select b.id, b.part_id, s.part_id as internal from part_supplierpricebreak b"
        " join part_supplierpart s on s.id = b.part_id"
    )
    found = api.all("/api/company/price-break/")
    assert {b["pk"]: b["part"] for b in found} == {b["id"]: b["part_id"] for b in breaks}
    both = {r["part_id"] for r in breaks} & {r["internal"] for r in breaks}
    differing = 0
    for number in sorted(both)[:10]:
        supplier = sum(r["part_id"] == number for r in breaks)
        internal = sum(r["internal"] == number for r in breaks)
        differing += supplier != internal
        assert api.count("/api/company/price-break/", part=number) == supplier
        assert api.count("/api/company/price-break/", base_part=number) == internal
    assert differing


@probe
def internal_part_ids(api: Api) -> None:
    sources = {
        "/api/company/part/": "select id, part_id as part from part_supplierpart",
        "/api/stock/": "select id, part_id as part from stock_stockitem",
        "/api/order/so-line/": "select id, part_id as part from order_salesorderlineitem",
        "/api/order/so-allocation/": "select a.id, i.part_id as part"
        " from order_salesorderallocation a join stock_stockitem i on i.id = a.item_id",
    }
    for path, sql in sources.items():
        expected = {r["id"]: r["part"] for r in rows(sql)}
        assert {r["pk"]: r["part"] for r in api.all(path)} == expected
        # The most used part. On stock, leave out its variants, which are included by default.
        number, used = Counter(part for part in expected.values() if part).most_common(1)[0]
        exact = {"include_variants": "false"} if path == "/api/stock/" else {}
        assert api.count(path, part=number, **exact) == used
    supplied = {
        r["id"]: r["supplier_part_id"]
        for r in rows("select id, supplier_part_id from stock_stockitem")
    }
    assert {r["pk"]: r["supplier_part"] for r in api.all("/api/stock/")} == supplied
    number, used = Counter(part for part in supplied.values() if part).most_common(1)[0]
    assert api.count("/api/stock/", supplier_part=number) == used


@probe
def stock_item_ids(api: Api) -> None:
    tables = {
        "/api/order/so-allocation/": "order_salesorderallocation",
        "/api/order/transfer-order-allocation/": "order_transferorderallocation",
        "/api/order/ro-line/": "order_returnorderlineitem",
    }
    parts = {item["pk"]: item["part"] for item in api.all("/api/stock/")}
    for path, table in tables.items():
        records = api.all(path)
        expected = {r["id"]: r["item_id"] for r in rows(f"select id, item_id from {table}")}
        assert {r["pk"]: r["item"] for r in records} == expected
        if path == "/api/order/ro-line/":
            item = records[0]["item"]
            assert api.count(path, item=item) == sum(i == item for i in expected.values())
            assert not any("part" in r for r in records)
        else:
            assert all(r["part"] == parts[r["item"]] for r in records)


@probe
def codes_are_not_unique(api: Api) -> None:
    parts, stock = api.all("/api/part/"), api.all("/api/stock/")
    assert max(Counter(p["name"] for p in parts).values()) > 1
    assert max(Counter(p["IPN"] for p in parts if p["IPN"]).values()) > 1
    assert any(not p["IPN"] for p in parts)
    for field in ("serial", "batch"):
        holders = defaultdict(set)
        for item in stock:
            if item[field]:
                holders[item[field]].add(item["part"])
        assert max(len(found) for found in holders.values()) > 1


# Purchasing units


@probe
def purchase_lines_count_packs(api: Api) -> None:
    packs = {s["pk"]: s["pack_quantity_native"] for s in api.all("/api/company/part/")}
    is_open = {o["pk"]: o["status"] in OPEN["po"] for o in api.all("/api/order/po/")}
    units: dict[int, float] = defaultdict(float)
    lines: dict[int, float] = defaultdict(float)
    for line in api.all("/api/order/po-line/"):
        left = line["quantity"] - line["received"]
        if line["part"] and is_open[line["order"]] and left > 0:
            units[line["internal_part"]] += left * packs[line["part"]]
            lines[line["internal_part"]] += left
    ordering = {p["pk"]: p["ordering"] for p in api.all("/api/part/")}
    assert all(ordering[part] == pytest.approx(units[part]) for part in ordering)
    assert any(ordering[part] != pytest.approx(lines[part]) for part in ordering)
    # The total has no pack size in it, so the price is for whatever the quantity counts.
    packed = [
        line
        for line in api.all("/api/order/po-line/")
        if line["part"] and line["purchase_price"] and packs[line["part"]] != 1
    ]
    assert packed
    for line in packed:
        total = line["quantity"] * line["purchase_price"] * (1 - line["discount"] / 100)
        assert line["total_price"] == pytest.approx(total, abs=0.01)


@probe
def on_order_units(api: Api) -> None:
    left = {
        r["part_id"]: r["left"]
        for r in rows(
            "select l.part_id, sum(l.quantity - l.received)::float as left"
            " from order_purchaseorderlineitem l join order_purchaseorder o on o.id = l.order_id"
            " where o.status in (10, 20, 25) and l.quantity > l.received group by l.part_id"
        )
    }
    units: dict[int, float] = defaultdict(float)
    packs: dict[int, float] = defaultdict(float)
    for part in api.all("/api/company/part/"):
        assert part["on_order"] == pytest.approx(left.get(part["pk"], 0))
        units[part["part"]] += part["on_order"] * part["pack_quantity_native"]
        packs[part["part"]] += part["on_order"]
    ordering = {p["pk"]: p["ordering"] for p in api.all("/api/part/")}
    assert all(ordering[part] == pytest.approx(units[part]) for part in ordering)
    assert any(ordering[part] != pytest.approx(packs[part]) for part in ordering)


@probe
def price_breaks_per_pack(api: Api) -> None:
    prices = rows("""
        select p.supplier_price_min::float as low,
            min(b.price / s.pack_quantity_native)::float as unit, min(b.price)::float as pack
        from part_supplierpricebreak b join part_supplierpart s on s.id = b.part_id
        join part_partpricing p on p.part_id = s.part_id
        group by p.id having bool_and(b.price_currency = p.currency)
            and bool_or(s.pack_quantity_native <> 1)""")
    assert prices
    assert all(price["low"] == pytest.approx(price["unit"], abs=1e-5) for price in prices)
    assert any(price["low"] != pytest.approx(price["pack"], abs=1e-5) for price in prices)


# Stock


@probe
def in_stock_definition(api: Api) -> None:
    everything = one("select count(*) from stock_stockitem")
    on_hand = one(f"select count(*) from stock_stockitem s where {IN_STOCK}")
    assert on_hand < everything
    assert api.count("/api/stock/") == everything
    assert api.count("/api/stock/", in_stock="true") == on_hand
    assert api.count("/api/stock/", in_stock="false") == everything - on_hand
    expected = {r["id"] for r in rows(f"select s.id from stock_stockitem s where {IN_STOCK}")}
    assert {item["pk"] for item in api.all("/api/stock/") if item["in_stock"]} == expected


@probe
def available_stock_statuses(api: Api) -> None:
    values = api.get("/api/stock/status/")["values"].values()
    labels = {v["key"]: v["label"] for v in values}
    available = {"OK", "Attention needed", "Damaged", "Returned"}
    assert available | {"Destroyed", "Rejected", "Lost", "Quarantined"} <= set(labels.values())
    rest = IN_STOCK.replace("and s.status in (10, 50, 55, 85)", "")
    assert rest != IN_STOCK
    eligible = {r["id"] for r in rows(f"select s.id from stock_stockitem s where {rest}")}
    kept: set[str] = set()
    left_out: set[str] = set()
    for item in api.all("/api/stock/"):
        if item["pk"] in eligible:
            (kept if item["in_stock"] else left_out).add(labels[item["status"]])
    assert kept <= available
    assert left_out
    assert not left_out & available


@probe
def part_stock_totals(api: Api) -> None:
    own = {
        r["part_id"]: r["total"]
        for r in rows(
            "select s.part_id, sum(s.quantity)::float as total from stock_stockitem s"
            f" where {IN_STOCK} group by s.part_id"
        )
    }
    below = {
        r["root"]: r["total"]
        for r in rows(f"""
            with recursive tree as (
                select variant_of_id as root, id from part_part where variant_of_id is not null
                union all
                select t.root, p.id from tree t join part_part p on p.variant_of_id = t.id)
            select t.root, sum(s.quantity)::float as total from tree t
            join stock_stockitem s on s.part_id = t.id where {IN_STOCK} group by t.root""")
    }
    assert below
    parts = api.all("/api/part/")
    for part in parts:
        assert part["in_stock"] == pytest.approx(own.get(part["pk"], 0))
        assert part["variant_stock"] == pytest.approx(below.get(part["pk"], 0))
        assert part["total_in_stock"] == pytest.approx(part["in_stock"] + part["variant_stock"])
    with_own = sum(part["in_stock"] > 0 for part in parts)
    assert api.count("/api/part/", has_stock="true") == with_own
    assert with_own < sum(part["total_in_stock"] > 0 for part in parts)


@probe
def part_unallocated_stock(api: Api) -> None:
    parts = api.all("/api/part/")
    for part in parts:
        allocated = part["allocated_to_build_orders"] + part["allocated_to_sales_orders"]
        left = max(0, part["total_in_stock"] - allocated)
        assert part["unallocated_stock"] == pytest.approx(left)
    children: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for part in parts:
        children[part["variant_of"]].append(part)

    def variants(pk: int) -> Iterator[dict[str, Any]]:
        for child in children[pk]:
            yield child
            yield from variants(child["pk"])

    compared = 0
    for part in parts:
        below = sum(
            v["allocated_to_build_orders"] + v["allocated_to_sales_orders"]
            for v in variants(part["pk"])
        )
        if below and part["unallocated_stock"] >= below:
            needs = api.get(f"/api/part/{part['pk']}/requirements/")
            assert needs["unallocated_stock"] == pytest.approx(part["unallocated_stock"] - below)
            compared += 1
    assert compared
    # Stock allocated to a transfer order is still counted as unallocated.
    assert one("select count(*) from order_transferorderallocation")


@probe
def allocated_stock_filter(api: Api) -> None:
    matching = one(
        "select count(*) from stock_stockitem s where exists"
        " (select 1 from order_salesorderallocation a where a.item_id = s.id) or exists"
        " (select 1 from order_transferorderallocation a where a.item_id = s.id) or exists"
        " (select 1 from build_builditem b where b.stock_item_id = s.id)"
    )
    page = api.get("/api/stock/", allocated="true", limit=10_000)
    assert page["count"] == matching
    released = {item["pk"] for item in page["results"] if item["allocated"] == 0}
    shipped = {
        r["item_id"]
        for r in rows(
            "select a.item_id from order_salesorderallocation a"
            " join order_salesordershipment h on h.id = a.shipment_id"
            " where h.shipment_date is not null"
        )
    }
    assert released & shipped
    # Every item with something still allocated matches the filter too.
    listed = {item["pk"] for item in page["results"]}
    assert {item["pk"] for item in api.all("/api/stock/") if item["allocated"] > 0} <= listed


@probe
def low_stock_filter(api: Api) -> None:
    parts = api.all("/api/part/")
    low = {p["pk"] for p in parts if p["minimum_stock"] > 0 and _short(p, "total_in_stock")}
    assert low
    assert any(p["minimum_stock"] == 0 for p in parts)
    page = api.get("/api/part/", low_stock="true", limit=10_000)
    assert {p["pk"] for p in page["results"]} == low


def _short(part: dict[str, Any], field: str) -> bool:
    return bool(part[field] < part["minimum_stock"])


# Variants, categories and locations


@probe
def include_variants_defaults(api: Api) -> None:
    sources = {
        "/api/stock/": ("part", "true", "select id, part_id as part from stock_stockitem"),
        "/api/order/so/": (
            "part",
            "false",
            "select order_id as id, part_id as part from order_salesorderlineitem",
        ),
        "/api/order/ro/": (
            "part",
            "false",
            "select l.order_id as id, i.part_id as part from order_returnorderlineitem l"
            " join stock_stockitem i on i.id = l.item_id",
        ),
        "/api/order/transfer-order/": (
            "part",
            "false",
            "select order_id as id, part_id as part from order_transferorderlineitem",
        ),
        "/api/order/so-allocation/": (
            "part",
            "false",
            "select a.id, i.part_id as part from order_salesorderallocation a"
            " join stock_stockitem i on i.id = a.item_id",
        ),
    }
    for path, (name, default, sql) in sources.items():
        found = rows(f"""
            with recursive tree as (
                select id as root, id from part_part 
                union all
                select t.root, p.id from tree t join part_part p on p.variant_of_id = t.id),
            used as ({sql})
            select t.root, count(distinct u.id) as with_variants,
                count(distinct u.id) filter (where t.id = t.root) as exact
            from tree t join used u on u.part = t.id group by t.root
            order by count(distinct u.id) - count(distinct u.id) filter (where t.id = t.root) desc,
                t.root limit 1""")
        (best,) = found
        counts = {"true": best["with_variants"], "false": best["exact"]}
        for value, expected in counts.items():
            sent = {name: best["root"], "include_variants": value}
            assert api.count(path, **sent) == expected, path
        assert api.count(path, **{name: best["root"]}) == counts[default], path
        # Only useful evidence of a default where the two differ.
        assert counts["true"] != counts["false"], path
        assert api.count(path, include_variants="false") == api.count(path), path


@probe
def variant_of_and_ancestor(api: Api) -> None:
    root = one(
        "select p.variant_of_id from part_part p join part_part c on c.variant_of_id = p.id"
        " where p.variant_of_id is not null order by 1 limit 1"
    )
    direct = {r["id"] for r in rows(f"select id from part_part where variant_of_id = {root}")}
    tree = {
        r["id"]
        for r in rows(
            f"with recursive t as (select id from part_part where variant_of_id = {root} union all"
            " select p.id from t join part_part p on p.variant_of_id = t.id) select id from t"
        )
    }
    assert direct < tree
    for name, expected in (("variant_of", direct), ("ancestor", tree)):
        page = api.get("/api/part/", limit=1000, **{name: root})
        assert {part["pk"] for part in page["results"]} == expected


CONTAINERS = [
    # Path of the contents, filter, contents table and column, container table
    ("/api/stock/", "location", "stock_stockitem", "location_id", "stock_stocklocation"),
    ("/api/part/", "category", "part_part", "category_id", "part_partcategory"),
]
TREE = (
    "with recursive tree as (select id as root, id from {0} union all"
    " select t.root, c.id from tree t join {0} c on c.parent_id = t.id)"
)


@probe
def contents_cascade(api: Api) -> None:
    for path, name, table, column, containers in CONTAINERS:
        (best,) = rows(
            f"{TREE.format(containers)} select t.root, count(*) as every,"
            f" count(*) filter (where t.id = t.root) as direct from tree t"
            f" join {table} x on x.{column} = t.id group by t.root"
            " having count(*) filter (where t.id = t.root) > 0"
            " order by count(*) filter (where t.id <> t.root) desc, t.root limit 1"
        )
        assert best["every"] > best["direct"]
        assert api.count(path, **{name: best["root"]}) == best["every"]
        assert api.count(path, **{name: best["root"]}, cascade="false") == best["direct"]


@probe
def null_and_unknown_containers(api: Api) -> None:
    for path, name, table, column, containers in CONTAINERS:
        everything = api.count(path)
        without = one(f"select count(*) from {table} where {column} is null")
        assert without != everything
        assert api.count(path, **{name: "null"}, cascade="false") == without
        assert api.count(path, **{name: "null"}) == everything
        unknown = one(f"select max(id) + 1000 from {containers}")
        assert api.count(path, **{name: unknown}) == everything


@probe
def tree_parent_is_direct(api: Api) -> None:
    for path, table in (
        ("/api/stock/location/", "stock_stocklocation"),
        ("/api/part/category/", "part_partcategory"),
    ):
        (best,) = rows(
            f"{TREE.format(table)} select t.root, count(*) - 1 as every, (select count(*) from"
            f" {table} c where c.parent_id = t.root) as direct from tree t group by t.root"
            " order by 2 desc, 1 limit 1"
        )
        assert best["every"] > best["direct"]
        assert api.count(path, parent=best["root"]) == best["direct"]
        assert api.count(path, parent=best["root"], cascade="true") == best["every"]


@probe
def container_counts_include_children(api: Api) -> None:
    for path, records, contents, levels, table, column in (
        ("/api/stock/location/", "stock_stocklocation", "items", "sublocations", "stock_stockitem",
         "location_id"),
        ("/api/part/category/", "part_partcategory", "part_count", "subcategories", "part_part",
         "category_id"),
    ):  # fmt: skip
        expected = {
            r["root"]: (r["contents"], r["levels"])
            for r in rows(
                f"{TREE.format(records)} select t.root, count(*) - 1 as levels, sum((select"
                f" count(*) from {table} x where x.{column} = t.id))::int as contents"
                " from tree t group by t.root"
            )
        }
        found = api.get(path, limit=1000, cascade="true")["results"]
        assert {r["pk"]: (r[contents], r[levels]) for r in found} == expected


# Orders


@probe
def custom_statuses(api: Api) -> None:
    states = {
        (r["model"], r["key"]): r
        for r in rows(
            "select c.model, s.key, s.label, s.logical_key"
            " from common_inventreecustomuserstatemodel"
            " s join django_content_type c on c.id = s.model_id"
        )
    }
    for path, model in (
        ("/api/order/po/", "purchaseorder"),
        ("/api/order/so/", "salesorder"),
        ("/api/stock/", "stockitem"),
    ):
        listed = {v["key"]: v["label"] for v in api.get(f"{path}status/")["values"].values()}
        custom = [r for r in api.all(path) if (model, r["status_custom_key"]) in states]
        assert custom
        for record in custom:
            state = states[model, record["status_custom_key"]]
            assert record["status"] == state["logical_key"]
            assert record["status_text"] == state["label"] == listed[state["key"]]


@probe
def status_filter_is_exact(api: Api) -> None:
    for path, table in (
        *(TABLES[name] for name in ("po", "so")),
        ("/api/stock/", "stock_stockitem"),
    ):
        (used,) = rows(
            f"select status, status_custom_key as custom, count(*) as n from {table}"
            " where status_custom_key is not null and status_custom_key <> status"
            " group by 1, 2 order by 3 desc limit 1"
        )
        built_in = one(f"select count(*) from {table} where status = {used['status']}")
        assert api.count(path, status=used["status"]) == built_in - used["n"]
        assert api.count(path, status=used["custom"]) == used["n"]
        if path != "/api/stock/":
            lines = path.rstrip("/") + "-line/"
            expected = one(
                f"select count(*) from {table}lineitem l"
                f" join {table} o on o.id = l.order_id where o.status = {used['status']}"
            )
            assert expected
            assert api.count(lines, order_status=used["status"]) == expected
            assert api.count(lines, order_status=used["custom"]) == 0


@probe
def status_codes_by_order_type(api: Api) -> None:
    expected = {"po": "Placed", "so": "Shipped", "ro": "In Progress", "transfer": "Issued"}
    for name, label in expected.items():
        path, _ = TABLES[name]
        found = {
            r["status_text"]
            for r in api.all(path)
            if r["status"] == 20 and r["status_custom_key"] in (None, 20)
        }
        assert found == {label}
        if name != "transfer":  # Its status endpoint is not in the reduced spec.
            listed = api.get(f"{path}status/")["values"].values()
            assert label in {v["label"] for v in listed if v["key"] == 20}
    sales = api.get("/api/order/so/status/")["values"].values()
    assert [v["label"] for v in sales if v["key"] == 15] == ["In Progress"]


@probe
def outstanding_orders(api: Api) -> None:
    for name, codes in OPEN.items():
        path, table = TABLES[name]
        found = one(f"select count(*) from {table} where status in {codes}")
        assert 0 < found < api.count(path)
        assert api.count(path, outstanding="true") == found
    shipped = api.get("/api/order/so/", outstanding="true", limit=1000)["results"]
    assert "Shipped" in {order["status_text"] for order in shipped}


@probe
def unreceived_lines_are_open_only(api: Api) -> None:
    lines = "order_purchaseorderlineitem l join order_purchaseorder o on o.id = l.order_id"
    full = one(f"select count(*) from {lines} where l.received >= l.quantity")
    short = one(f"select count(*) from {lines} where l.received < l.quantity")
    still_open = one(
        f"select count(*) from {lines} where l.received < l.quantity and o.status in {OPEN['po']}"
    )
    assert still_open < short
    assert api.count("/api/order/po-line/", received="true") == full
    assert api.count("/api/order/po-line/", received="false") == still_open


@probe
def date_filters_are_exclusive(api: Api) -> None:
    columns = {
        "created": "creation_date",
        "target_date": "target_date",
        "start_date": "start_date",
        "completed": "complete_date",
    }
    tested = set()
    for name, (path, table) in TABLES.items():
        for prefix, column in columns.items():
            if (name, prefix) == ("so", "completed"):
                column = "shipment_date"
            days = rows(
                f"select {column}::text as day, count(*) from {table} where {column} is not null"
                " group by 1 order by 2 desc, 1 limit 1"
            )
            if not days:
                continue
            day = days[0]["day"]
            for suffix, sign in (("before", "<"), ("after", ">")):
                expected = one(f"select count(*) from {table} where {column} {sign} '{day}'")
                assert api.count(path, **{f"{prefix}_{suffix}": day}) == expected
            tested.add(prefix)
    assert tested == set(columns)


@probe
def sales_completed_date(api: Api) -> None:
    assert not any("complete_date" in order for order in api.all("/api/order/so/"))
    for name, column in (("so", "shipment_date"), ("po", "complete_date")):
        path, table = TABLES[name]
        day = one(
            f"select (percentile_disc(0.5) within group (order by {column}))::text from {table}"
        )
        for suffix, sign in (("before", "<"), ("after", ">")):
            expected = one(f"select count(*) from {table} where {column} {sign} '{day}'")
            assert expected
            assert api.count(path, **{f"completed_{suffix}": day}) == expected


def _added_up(api: Api, kind: str, price: str, *, discounted: bool = True) -> dict[int, float]:
    """Each order's lines and extra lines added up, for orders with one currency throughout."""
    totals: dict[int, float] = defaultdict(float)
    currencies: dict[int, set[str]] = defaultdict(set)
    for path, field in (
        (f"/api/order/{kind}-line/", price),
        (f"/api/order/{kind}-extra-line/", "price"),
    ):
        for line in api.all(path):
            if line[field]:
                off = line["discount"] if discounted else 0
                totals[line["order"]] += line["quantity"] * line[field] * (1 - off / 100)
                currencies[line["order"]].add(line[f"{field}_currency"])
    orders = {o["pk"]: o["order_currency"] for o in api.all(f"/api/order/{kind}/")}
    return {pk: total for pk, total in totals.items() if currencies[pk] == {orders[pk]}}


def _wrong(api: Api, kind: str, totals: dict[int, float]) -> set[int]:
    orders = {o["pk"]: o["total_price"] for o in api.all(f"/api/order/{kind}/")}
    return {pk for pk, total in totals.items() if orders[pk] != pytest.approx(total, abs=0.01)}


@probe
def line_prices_before_discount(api: Api) -> None:
    discounted = 0
    for line in api.all("/api/order/po-line/"):
        if line["purchase_price"]:
            after = line["quantity"] * line["purchase_price"] * (1 - line["discount"] / 100)
            assert line["total_price"] == pytest.approx(after, abs=0.01)
            discounted += line["discount"] > 0
    assert discounted
    assert not _wrong(api, "so", _added_up(api, "so", "sale_price"))
    assert _wrong(api, "so", _added_up(api, "so", "sale_price", discounted=False))


@probe
def extra_lines(api: Api) -> None:
    for kind, price, done in (
        ("po", "purchase_price", "received"),
        ("so", "sale_price", "shipped"),
    ):
        totals = _added_up(api, kind, price)
        extra = {
            line["order"] for line in api.all(f"/api/order/{kind}-extra-line/") if line["price"]
        }
        assert extra & set(totals)
        assert not _wrong(api, kind, totals)
        lines = api.all(f"/api/order/{kind}-line/")
        regular = Counter(line["order"] for line in lines)
        complete = Counter(line["order"] for line in lines if line[done] >= line["quantity"])
        for order in api.all(f"/api/order/{kind}/"):
            assert order["line_items"] == regular[order["pk"]]
            assert order["completed_lines"] == complete[order["pk"]]


@probe
def sales_line_allocated(api: Api) -> None:
    allocated = {
        r["line_id"]: r["total"]
        for r in rows(
            "select line_id, sum(quantity)::float as total"
            " from order_salesorderallocation group by 1"
        )
    }
    virtual = {part["pk"] for part in api.all("/api/part/") if part["virtual"]}
    shipped = {True: 0, False: 0}
    for line in api.all("/api/order/so-line/"):
        assert line["allocated"] == pytest.approx(allocated.get(line["pk"], 0))
        is_virtual = line["part"] in virtual
        if is_virtual:
            assert line["allocated"] == 0
        else:
            assert line["allocated"] >= line["shipped"]
        shipped[is_virtual] += line["shipped"] > 0
    assert all(shipped.values())


@probe
def shipment_fields(api: Api) -> None:
    path, table = "/api/order/so/shipment/", "order_salesordershipment"
    for name, column in (("shipped", "shipment_date"), ("delivered", "delivery_date")):
        for value, test in (("true", "is not null"), ("false", "is null")):
            expected = one(f"select count(*) from {table} where {column} {test}")
            assert expected
            assert api.count(path, **{name: value}) == expected
    records = {
        r["shipment_id"]: (r["records"], r["quantity"])
        for r in rows(
            "select shipment_id, count(*) as records, sum(quantity)::float as quantity"
            " from order_salesorderallocation where shipment_id is not null group by 1"
        )
    }
    for shipment in api.all(path):
        assert shipment["allocated_items"] == records.get(shipment["pk"], (0, 0))[0]
    assert any(count != quantity for count, quantity in records.values())


# Text and paging


@probe
def text_matching(api: Api) -> None:
    name = one("select name from company_company where name ~ '^[A-Za-z]{5,}$' order by id limit 1")
    sku = one(
        'select "SKU" from part_supplierpart where "SKU" ~ \'^[A-Za-z]{2}[A-Za-z0-9-]{5,}$\''
        " order by id limit 1"
    )
    for path, field, value in (
        ("/api/company/", "name", name),
        ("/api/company/part/", "SKU", sku),
    ):
        assert api.count(path, **{field: value}) > 0
        assert api.count(path, **{field: value.swapcase()}) == 0
        assert api.count(path, **{field: value[:-1]}) == 0
        assert api.count(path, search=value[:-1].swapcase()) > 0
    for path, column, table in (
        ("/api/company/", "name", "company_company"),
        ("/api/company/part/", "description", "part_supplierpart"),
        ("/api/part/", "name", "part_part"),
        ("/api/stock/", "batch", "stock_stockitem"),
        ("/api/order/po/", "description", "order_purchaseorder"),
        ("/api/order/so/", "description", "order_salesorder"),
    ):
        value = one(
            f"select {column} from {table} where {column} ~ '[A-Za-z]{{4}}' order by id limit 1"
        )
        word = max(value.replace(",", " ").split(), key=len)
        found = api.count(path, search=word[1:].swapcase())
        assert found > 0, path
        assert api.count(path, search=f"{word} zzqqxx") == 0, path


@probe
def list_paging(api: Api) -> None:
    (fact,) = [fact for fact in REGISTER.facts if fact.id == "list-paging"]
    paths = {op.operation_id: op.path for op in load_reduced_spec().operations}
    for operation in fact.affects[0].operations or ():
        path = paths[operation]
        page = api.get(path, limit=1)
        assert set(page) == {"count", "next", "previous", "results"}
        assert len(page["results"]) == 1
        queries: list[dict[str, int]] = [{}]
        if page["count"] < 500:  # Whole lists are slow, so the long ones are fetched once.
            queries += [{"offset": 1}, {"limit": 0}]
        for query in queries:
            found = api.get(path, **query)
            assert isinstance(found, list), path
            assert len(found) == page["count"], path
    # The lists that do not take `limit` are always plain arrays.
    unpaged = [
        path
        for path, item in load_reduced_spec().document["paths"].items()
        if item["get"]["operationId"].endswith("_list")
        and "limit" not in {p["name"] for p in item["get"].get("parameters", [])}
    ]
    # Named here, so that a new endpoint fails this test instead of being called by it.
    assert set(unpaged) == {
        "/api/flags/",
        "/api/importer/models/",
        "/api/order/po/{id}/_transitions/",
    }
    for path in unpaged:
        order = one("select min(id) from order_purchaseorder")
        assert isinstance(api.get(path.replace("{id}", str(order))), list), path


# Endpoints that look like the ones above

DESCENDANTS = (
    "with recursive tree as (select id as root, id from part_part union all"
    " select t.root, p.id from tree t join part_part p on p.variant_of_id = t.id)"
)
RATES = "(select currency, value::float as rate from exchange_rate) r"


@probe
def allocation_kinds(api: Api) -> None:
    held = {}
    for path, table, field, column in (
        ("/api/build/item/", "build_builditem", "stock_item", "stock_item_id"),
        ("/api/order/so-allocation/", "order_salesorderallocation", "item", "item_id"),
        ("/api/order/transfer-order-allocation/", "order_transferorderallocation", "item",
         "item_id"),
    ):  # fmt: skip
        expected = {r["id"]: r["item"] for r in rows(f"select id, {column} as item from {table}")}
        assert {r["pk"]: r[field] for r in api.all(path)} == expected
        held[path] = set(expected.values())
    for path, items in held.items():
        assert items - set().union(*(other for name, other in held.items() if name != path))
    number, used = Counter(r["stock_item"] for r in api.all("/api/build/item/")).most_common(1)[0]
    assert api.count("/api/build/item/", stock_item=number) == used


@probe
def build_part_meanings(api: Api) -> None:
    made = {r["id"]: r["part_id"] for r in rows("select id, part_id from build_build")}
    assert {r["pk"]: r["part"] for r in api.all("/api/build/")} == made
    lines = rows(
        "select l.id, b.part_id as made, i.sub_part_id as component from build_buildline l"
        " join build_build b on b.id = l.build_id join part_bomitem i on i.id = l.bom_item_id"
    )
    components = {r["id"]: r["component"] for r in lines}
    assert {r["pk"]: r["part"] for r in api.all("/api/build/line/")} == components
    allocations = rows(
        "select a.id, s.part_id as part, i.sub_part_id as component from build_builditem a"
        " join stock_stockitem s on s.id = a.stock_item_id"
        " join build_buildline l on l.id = a.build_line_id"
        " join part_bomitem i on i.id = l.bom_item_id"
    )
    # A part that is both made and used as a component tells the first two filters apart.
    both = sorted(set(made.values()) & set(components.values()))
    differing = 0
    for part in both[:10]:
        builds, needed = (sum(v == part for v in m.values()) for m in (made, components))
        differing += builds != needed
        assert api.count("/api/build/", part=part) == builds
        assert api.count("/api/build/line/", part=part) == needed
    assert differing
    other = [r for r in allocations if r["part"] != r["component"]]
    assert other
    for part in {r[key] for r in other for key in ("part", "component")}:
        expected = sum(r["part"] == part for r in allocations)
        assert api.count("/api/build/item/", part=part) == expected
    substitutes = {
        (r["component"], r["part"])
        for r in rows(
            "select i.sub_part_id as component, s.part_id as part from part_bomitemsubstitute s"
            " join part_bomitem i on i.id = s.bom_item_id"
        )
    }
    variants = {(r["root"], r["id"]) for r in rows(f"{DESCENDANTS} select root, id from tree")}
    assert {(r["component"], r["part"]) for r in other} <= substitutes | variants


@probe
def bom_part_ids(api: Api) -> None:
    lines = {
        r["id"]: r
        for r in rows(
            "select id, part_id, sub_part_id, inherited, allow_variants from part_bomitem"
        )
    }
    found = {r["pk"]: (r["part"], r["sub_part"]) for r in api.all("/api/bom/")}
    assert found == {id_: (r["part_id"], r["sub_part_id"]) for id_, r in lines.items()}
    parents: dict[int, set[int]] = defaultdict(set)
    for r in rows(f"{DESCENDANTS} select root, id from tree where root <> id"):
        parents[r["id"]].add(r["root"])
    replaced = defaultdict(set)
    records = api.all("/api/bom/substitute/")
    substitutes = rows("select id, bom_item_id, part_id from part_bomitemsubstitute")
    assert {r["pk"]: (r["bom_item"], r["part"]) for r in records} == {
        r["id"]: (r["bom_item_id"], r["part_id"]) for r in substitutes
    }
    for r in substitutes:
        replaced[r["part_id"]].add(r["bom_item_id"])
        assert r["part_id"] != lines[r["bom_item_id"]]["sub_part_id"]
        expected = len([s for s in substitutes if s["part_id"] == r["part_id"]])
        assert api.count("/api/bom/substitute/", part=r["part_id"]) == expected

    def listed(**query: int) -> set[int]:
        return {r["pk"] for r in api.get("/api/bom/", limit=1000, **query)["results"]}

    inherits = [
        (part, own, extra)
        for part in sorted(parents)
        if (own := {i for i, r in lines.items() if r["part_id"] == part}) is not None
        and (
            extra := {
                i for i, r in lines.items() if r["part_id"] in parents[part] and r["inherited"]
            }
        )
    ]
    assert inherits
    for part, own, extra in inherits[:5]:
        assert listed(part=part) == own | extra
    by_variant = [
        part
        for part in sorted(parents)
        if any(r["allow_variants"] and r["sub_part_id"] in parents[part] for r in lines.values())
    ]
    assert by_variant
    for part in by_variant[:5] + sorted(replaced):
        direct = {i for i, r in lines.items() if r["sub_part_id"] == part}
        variant = {
            i for i, r in lines.items() if r["allow_variants"] and r["sub_part_id"] in parents[part]
        }
        assert variant | replaced[part] > direct & (variant | replaced[part])
        assert listed(uses=part) == direct | variant | replaced[part]


@probe
def build_quantities(api: Api) -> None:
    builds = {r["pk"]: r for r in api.all("/api/build/")}
    bom = {r["pk"]: r for r in api.all("/api/bom/")}
    adjusted = multiplied = 0
    # The server updates open build orders when a bill of materials changes, but not closed ones.
    lines = [
        line
        for line in api.all("/api/build/line/")
        if builds[line["build"]]["status"] in (10, 20, 25)
    ]
    different = []
    for line in lines:
        build, item = builds[line["build"]], bom[line["bom_item"]]
        plain = item["quantity"] * item["piece_count"] * build["quantity"]
        needed = plain * (1 + item["attrition"] / 100) + item["setup_quantity"]
        if step := item["rounding_multiple"]:
            needed = -(-round(needed / step, 6) // 1) * step
        if line["quantity"] != pytest.approx(needed, abs=1e-3):
            different.append(line["pk"])
        adjusted += line["quantity"] > plain + 1e-3
        multiplied += line["quantity"] != item["quantity"]
    assert adjusted
    assert multiplied
    # The dataset has one old line without its attrition. See docs/facts.md.
    assert len(different) <= 1
    made = {
        r["build_id"]: r["made"]
        for r in rows(
            "select build_id, sum(quantity)::float as made from stock_stockitem"
            " where build_id is not null and not is_building group by build_id"
        )
    }
    partly = [b for b in builds.values() if 0 < b["completed"] < b["quantity"]]
    assert partly
    assert all(b["completed"] == b["quantity"] for b in builds.values() if b["status"] == 40)
    # Finished stock can be split or changed later, so a few orders differ from their stock.
    matching = sum(b["completed"] == pytest.approx(made.get(b["pk"], 0)) for b in partly)
    assert matching > len(partly) / 2


@probe
def build_line_allocated(api: Api) -> None:
    current = {
        r["id"]: r["total"]
        for r in rows(
            "select build_line_id as id, sum(quantity)::float as total from build_builditem"
            " group by 1"
        )
    }
    complete = {b["pk"] for b in api.all("/api/build/") if b["status"] == 40}
    lines = api.all("/api/build/line/")
    for line in lines:
        assert line["allocated"] == pytest.approx(current.get(line["pk"], 0))
    used = [line for line in lines if line["build"] in complete and line["consumed"] > 0]
    assert used
    assert all(line["allocated"] == 0 for line in used)
    done = [
        line for line in lines if line["quantity"] - line["consumed"] <= line["allocated"] + 1e-6
    ]
    any_allocation = sum(line["allocated"] > 0 for line in lines)
    assert len(done) != any_allocation
    assert api.count("/api/build/line/", allocated="true") == len(done)
    assert api.count("/api/build/line/", allocated="false") == len(lines) - len(done)
    # Lines that are partly used and partly allocated show that the two do not overlap.
    mixed = [line for line in lines if line["consumed"] > 0 and line["allocated"] > 0]
    assert any(line["consumed"] > line["allocated"] for line in mixed)


@probe
def build_statuses(api: Api) -> None:
    labels = {v["key"]: v["label"] for v in api.get("/api/build/status/")["values"].values()}
    expected = {20: "Production", 30: "Cancelled", 40: "Complete"}
    assert expected.items() <= labels.items()
    builds = api.all("/api/build/")
    for code, label in expected.items():
        found = {
            b["status_text"]
            for b in builds
            if b["status"] == code and b["status_custom_key"] in (None, code)
        }
        assert found == {label}
        matching = one(f"select count(*) from build_build where status = {code}")
        assert api.count("/api/build/", status=code) == matching
    every = api.get("/api/generic/status/")
    for name in ("PurchaseOrder", "SalesOrder", "ReturnOrder", "TransferOrder"):
        other = {v["key"]: v["label"] for v in every[f"{name}Status"]["values"].values()}
        assert (other[30], other[40]) == ("Complete", "Cancelled")
    active = {code for code, label in labels.items() if label in ("Pending", "On Hold")} | {20}
    matching = sum(b["status"] in active for b in builds)
    assert 0 < matching < len(builds)
    assert api.count("/api/build/", outstanding="true") == matching


@probe
def status_lookups(api: Api) -> None:
    every = api.get("/api/generic/status/")
    single = {
        "BuildStatus": "/api/build/status/",
        "PurchaseOrderStatus": "/api/order/po/status/",
        "SalesOrderStatus": "/api/order/so/status/",
        "ReturnOrderStatus": "/api/order/ro/status/",
        "ReturnOrderLineStatus": "/api/order/ro-line/status/",
        "StockStatus": "/api/stock/status/",
    }
    # Only names that the server listed. It answers others with an error and records it.
    assert set(single) <= set(every)
    for name, path in single.items():
        body = api.get(path)
        assert body["status_class"] == name
        assert api.get(f"/api/generic/status/{name}/") == body
    custom = api.all("/api/generic/status/custom/")
    stored = rows(
        "select id, key, logical_key, reference_status from common_inventreecustomuserstatemodel"
    )
    assert {(c["pk"], c["key"], c["logical_key"], c["reference_status"]) for c in custom} == {
        tuple(r.values()) for r in stored
    }
    for state in custom:
        values = every[state["reference_status"]]["values"].values()
        built_in = {v["key"] for v in values if not v.get("custom")}
        assert state["key"] not in built_in
        assert state["logical_key"] in built_in


@probe
def price_break_kinds(api: Api) -> None:
    supplier = {
        r["id"]: r["part"] for r in rows("select id, part_id as part from part_supplierpart")
    }
    tables = {
        "/api/pricing/internal-price/": "part_partinternalpricebreak",
        "/api/pricing/sale-price/": "part_partsellpricebreak",
    }
    for path, table in tables.items():
        expected = {
            r["id"]: (r["part_id"], r["price"])
            for r in rows(f"select id, part_id, price::float as price from {table}")
        }
        found = {r["pk"]: (r["part"], float(r["price"])) for r in api.all(path)}
        assert found.keys() == expected.keys()
        for pk, (part, price) in found.items():
            assert (part, pytest.approx(price)) == expected[pk]
        counts = Counter(part for part, _ in expected.values())
        # The number is also a supplier part ID, of a part with a different number of breaks.
        telling = [p for p in counts if p in supplier and counts[supplier[p]] != counts[p]]
        assert telling
        for part in telling[:5]:
            assert api.count(path, part=part) == counts[part]


@probe
def part_pricing_record(api: Api) -> None:
    stored = rows("select id, part_id, overall_min::float as low from part_partpricing")
    by_id = {r["id"]: r for r in stored}
    # Numbers that are both a part ID and the ID of another part's pricing record.
    telling = [
        r
        for r in stored
        if r["part_id"] in by_id
        and None not in (r["low"], by_id[r["part_id"]]["low"])
        and by_id[r["part_id"]]["low"] != r["low"]
    ]
    assert telling
    for r in telling[:5]:
        found = api.get(f"/api/pricing/part/{r['part_id']}/")
        assert float(found["overall_min"]) == pytest.approx(r["low"], abs=1e-4)
    kinds = ("bom_cost", "purchase_cost", "internal_cost", "supplier_price", "variant_cost")
    columns = [
        f"{name}_{end}" for name in (*kinds, "overall", "sale_price") for end in ("min", "max")
    ]
    parts = {p["pk"]: p for p in api.all("/api/part/")}
    outside = 0
    for r in rows(
        f"select part_id, {', '.join(f'{c}::float as {c}' for c in columns)} from part_partpricing"
        " where override_min is null and override_max is null"
    ):
        for end in ("min", "max"):
            overall, sale = r[f"overall_{end}"], r[f"sale_price_{end}"]
            costs = [r[f"{kind}_{end}"] for kind in kinds]
            if overall is None:
                assert not any(cost is not None for cost in costs)
                continue
            assert any(
                cost == pytest.approx(overall, abs=1e-6) for cost in costs if cost is not None
            )
            shown = parts[r["part_id"]][f"pricing_{end}"]
            assert float(shown) == pytest.approx(overall, abs=1e-4)
            outside += sale is not None and (sale < overall if end == "min" else sale > overall)
    assert outside
    money = [f"{c}_currency" for c in columns]
    mixed = " or ".join(
        f"({c} is not null and {m} <> currency)" for c, m in zip(columns, money, strict=True)
    )
    assert one(f"select count(*) from part_partpricing where {mixed}") == 0
    assert one(
        "select count(*) from part_partpricing p join part_partinternalpricebreak b"
        " on b.part_id = p.part_id where b.price_currency <> p.currency"
    )


@probe
def exchange_rates(api: Api) -> None:
    body = api.get("/api/currency/exchange/")
    stored = {r["currency"]: r["rate"] for r in rows(f"select * from {RATES}")}
    assert {k: float(v) for k, v in body["exchange_rates"].items()} == pytest.approx(stored)
    assert stored[body["base_currency"]] == 1
    prices = rows(
        "select b.price_currency as currency, min(b.price)::float as price,"
        " max(p.internal_cost_min)::float as converted, max(p.currency) as base"
        " from part_partinternalpricebreak b join part_partpricing p on p.part_id = b.part_id"
        " group by b.part_id, b.price_currency having min(b.price) > 1"
        " and (select count(distinct o.price_currency) from part_partinternalpricebreak o"
        " where o.part_id = b.part_id) = 1"
    )
    foreign = [p for p in prices if p["currency"] != body["base_currency"] and p["converted"]]
    assert foreign
    for p in foreign:
        assert p["base"] == body["base_currency"]
        # Some stored amounts were calculated on another day, and differ by up to 7%.
        assert p["price"] / stored[p["currency"]] == pytest.approx(p["converted"], rel=0.07)
        assert p["price"] * stored[p["currency"]] != pytest.approx(p["converted"], rel=0.07)


@probe
def linked_records(api: Api) -> None:
    for path, table in (
        ("/api/parameter/", "part_partparameter"),
        ("/api/note/", "common_note"),
    ):
        expected = {
            r["id"]: (r["type"], r["model_id"])
            for r in rows(
                "select x.id, c.app_label || '.' || c.model as type, x.model_id"
                f" from {table} x join django_content_type c on c.id = x.model_type_id"
            )
        }
        found = {r["pk"]: (r["model_type"], r["model_id"]) for r in api.all(path)}
        assert found == expected
        kinds = defaultdict(set)
        for kind, number in expected.values():
            kinds[number].add(kind)
        kind, number = next(iter(expected.values()))
        if path == "/api/parameter/":
            number = min(n for n, k in kinds.items() if len(k) > 1)
            kind = min(kinds[number])
        else:
            # An ID with a note is also the ID of a part, which that note is not about.
            parts = {p["pk"] for p in api.all("/api/part/")}
            assert any(n in parts and k != "part.part" for k, n in expected.values())
        by_id = sum(n == number for _, n in expected.values())
        by_both = sum(pair == (kind, number) for pair in expected.values())
        assert api.count(path, model_id=number) == by_id
        assert api.count(path, model_id=number, model_type=kind) == by_both
        if path == "/api/parameter/":
            assert by_both < by_id


@probe
def parameter_values(api: Api) -> None:
    templates = {t["pk"]: t for t in api.all("/api/parameter/template/")}
    assert not any("data" in t or "value" in t for t in templates.values())
    scaled = empty = 0
    for p in api.all("/api/parameter/"):
        units = templates[p["template"]]["units"]
        if p["data_numeric"] is None:
            empty += 1
            with pytest.raises(ValueError, match="float"):
                float(p["data"])
        elif units in ("ohm", "ohms") and p["data"].endswith("k") and p["data"][:-1].isdigit():
            scaled += 1
            assert p["data_numeric"] == pytest.approx(1000 * int(p["data"][:-1]))
    assert scaled
    assert empty
    defaults = {
        r["pk"]: (r["category"], r["template"], r["default_value"])
        for r in api.all("/api/part/category/parameters/")
    }
    category = {p["pk"]: p["category"] for p in api.all("/api/part/")}
    values = defaultdict(set)
    for p in api.all("/api/parameter/"):
        if p["model_type"] == "part.part":
            values[category[p["model_id"]], p["template"]].add(p["data"])
    assert any(values[c, t] - {default} for c, t, default in defaults.values())


@probe
def project_code_ids(api: Api) -> None:
    codes = {r["id"]: r["code"] for r in rows("select id, code from common_projectcode")}
    assert {r["pk"]: r["code"] for r in api.all("/api/project-code/")} == codes
    sources = [*TABLES.values(), ("/api/build/", "build_build")]
    for path, table in sources:
        expected = {
            r["id"]: r["project_code_id"] for r in rows(f"select id, project_code_id from {table}")
        }
        records = api.all(path)
        assert {r["pk"]: r["project_code"] for r in records} == expected
        for r in records:
            if r["project_code"] is not None:
                assert r["project_code_label"] == codes[r["project_code"]]
        used = Counter(code for code in expected.values() if code)
        assert used, path
        number, count = used.most_common(1)[0]
        assert count < len(records)
        assert api.count(path, project_code=number) == count


@probe
def unit_lists(api: Api) -> None:
    custom = {u["name"] for u in api.all("/api/units/")}
    assert custom == {r["name"] for r in rows("select name from common_customunit")}
    assert custom < set(api.get("/api/units/all/")["available_units"])
