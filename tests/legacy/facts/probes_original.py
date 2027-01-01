"""What was true before and still is, under the new names: one probe for each fact.

Most follow Part 1's probe of the same name, in tests/test_facts_live.py.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator

import pytest
from test_facts_live import DESCENDANTS, IN_STOCK, OPEN, RATES, TREE

from rest_gauntlet.legacy.fixture import COPIES
from rest_gauntlet.legacy.profiles import Records

from .survey import Api, Row, day_first, number, one, probe, rows

ORDERS = {
    "po": ("order_po_list", "order_purchaseorder"),
    "so": ("account_order_list", "order_salesorder"),
    "ro": ("account_return_list", "order_returnorder"),
    "transfer": ("xfer_list", "order_transferorder"),
}


def key(record: Row) -> int:
    """The record's own ID, which the warehouse calls `rec_id` and writes as text."""
    return record["pk"] if "pk" in record else int(record["rec_id"])


def labels(api: Api, operation: str, **path: str) -> dict[int, str]:
    return {v["key"]: v["label"] for v in api.get(operation, **path)["values"].values()}


def transfer_labels(api: Api) -> dict[int, str]:
    return labels(api, "generic_status_retrieve", statusmodel="TransferOrderStatus")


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
    lines = [line for line in api.all("order_po_line_list") if line["part"] is not None]
    assert {line["pk"]: (line["part"], line["internal_part"]) for line in lines} == joined
    # A number that is both a supplier part and another internal part tells the filters apart.
    shared = one(
        "select s.id from part_supplierpart s"
        " join order_purchaseorderlineitem l on l.part_id = s.id"
        " join part_part p on p.id = s.id and p.purchaseable where s.part_id <> s.id"
        " and exists (select 1 from order_purchaseorderlineitem m join part_supplierpart t"
        " on t.id = m.part_id where t.part_id = s.id) order by s.id limit 1"
    )
    by_supplier_part = sum(part == shared for part, _ in joined.values())
    by_internal_part = sum(internal == shared for _, internal in joined.values())
    assert by_supplier_part != by_internal_part
    assert api.count("order_po_line_list", part=shared) == by_supplier_part
    assert api.count("order_po_line_list", base_part=shared) == by_internal_part


@probe
def purchase_order_part_filters(api: Api) -> None:
    orders = rows(
        "select distinct l.order_id, l.part_id, s.part_id as internal"
        " from order_purchaseorderlineitem l join part_supplierpart s on s.id = l.part_id"
    )
    both = {r["part_id"] for r in orders} & {r["internal"] for r in orders}
    differing = 0
    for shared in sorted(both)[:10]:
        supplier = len({r["order_id"] for r in orders if r["part_id"] == shared})
        internal = len({r["order_id"] for r in orders if r["internal"] == shared})
        differing += supplier != internal
        assert api.count("order_po_list", part=shared) == internal
        assert api.count("order_po_list", supplier_part=shared) == supplier
    assert differing


@probe
def price_break_part_ids(api: Api) -> None:
    breaks = rows(
        "select b.id, b.part_id, s.part_id as internal from part_supplierpricebreak b"
        " join part_supplierpart s on s.id = b.part_id"
    )
    found = api.all("company_price_break_list")
    assert {b["pk"]: b["part"] for b in found} == {b["id"]: b["part_id"] for b in breaks}
    both = {r["part_id"] for r in breaks} & {r["internal"] for r in breaks}
    differing = 0
    for shared in sorted(both)[:10]:
        supplier = sum(r["part_id"] == shared for r in breaks)
        internal = sum(r["internal"] == shared for r in breaks)
        differing += supplier != internal
        assert api.count("company_price_break_list", part=shared) == supplier
        assert api.count("company_price_break_list", base_part=shared) == internal
    assert differing


@probe
def internal_part_ids(api: Api) -> None:
    sources = {
        "company_part_list": "select id, part_id as part from part_supplierpart",
        "stock_list": "select id, part_id as part from stock_stockitem",
        "account_order_line_list": "select id, part_id as part from order_salesorderlineitem",
        "account_movement_list": "select a.id, i.part_id as part"
        " from order_salesorderallocation a join stock_stockitem i on i.id = a.item_id",
    }
    for operation, sql in sources.items():
        expected = {r["id"]: r["part"] for r in rows(sql)}
        found = {key(r): int(r["part"]) if r["part"] else None for r in api.all(operation)}
        assert found == expected
        # The most used part. On stock, leave out its variants, which are included by default.
        part, used = Counter(part for part in expected.values() if part).most_common(1)[0]
        exact = {"include_variants": "false"} if operation == "stock_list" else {}
        assert api.count(operation, part=part, **exact) == used
    supplied = {
        r["id"]: r["supplier_part_id"]
        for r in rows("select id, supplier_part_id from stock_stockitem")
    }
    assert {key(r): number(r["supplier_part"]) for r in api.all("stock_list")} == supplied
    part, used = Counter(part for part in supplied.values() if part).most_common(1)[0]
    assert api.count("stock_list", supplier_part=part) == used


@probe
def stock_item_ids(api: Api) -> None:
    parts = {key(item): int(item["part"]) for item in api.all("stock_list")}
    for operation, field, table in (
        ("account_movement_list", "stockItem", "order_salesorderallocation"),
        ("xfer_alloc_list", "stock_item", "order_transferorderallocation"),
        ("account_return_line_list", "stockItem", "order_returnorderlineitem"),
    ):
        records = api.all(operation)
        expected = {r["id"]: r["item_id"] for r in rows(f"select id, item_id from {table}")}
        assert {key(r): int(r[field]) for r in records} == expected
        if operation == "account_return_line_list":
            item = records[0][field]
            assert api.count(operation, stockItem=item) == list(expected.values()).count(item)
            assert not any("part" in r for r in records)
        else:
            assert all(int(r["part"]) == parts[int(r[field])] for r in records)


@probe
def codes_are_not_unique(api: Api) -> None:
    parts, stock = api.all("pt_mstr_list"), api.all("stock_list")
    assert max(Counter(p["name"] for p in parts).values()) > 1
    assert max(Counter(p["IPN"] for p in parts if p["IPN"]).values()) > 1
    assert any(not p["IPN"] for p in parts)
    for field in ("serial", "lot"):
        holders = defaultdict(set)
        for item in stock:
            if item[field]:
                holders[item[field]].add(item["part"])
        assert max(len(found) for found in holders.values()) > 1


# Purchasing units


@probe
def purchase_lines_count_packs(api: Api) -> None:
    packs = {s["pk"]: s["pack_quantity_native"] for s in api.all("company_part_list")}
    is_open = {o["pk"]: o["status"] in OPEN["po"] for o in api.all("order_po_list")}
    units: dict[int, float] = defaultdict(float)
    plain: dict[int, float] = defaultdict(float)
    received: dict[tuple[int, int], float] = defaultdict(float)
    for line in api.all("order_po_line_list"):
        left = line["quantity"] - line["received"]
        if line["part"] and is_open[line["order"]] and left > 0:
            units[line["internal_part"]] += left * packs[line["part"]]
            plain[line["internal_part"]] += left
        if line["part"] and packs[line["part"]] != 1 and line["received"]:
            received[line["order"], line["part"]] += line["received"]
    on_order = {p["pk"]: p["oo"] for p in api.all("pt_mstr_list")}
    assert all(on_order[part] == pytest.approx(units[part]) for part in on_order)
    assert any(on_order[part] != pytest.approx(plain[part]) for part in on_order)
    # The total has no pack size in it, so the price is for whatever the quantity counts.
    packed = [
        line
        for line in api.all("order_po_line_list")
        if line["part"] and line["purchase_price"] and packs[line["part"]] != 1
    ]
    assert packed
    for line in packed:
        total = line["quantity"] * line["purchase_price"] * (1 - line["discount"] / 100)
        assert line["total_price"] == pytest.approx(total, abs=0.01)
    # Most received stock has been used since. What is left whole is packs times pack size.
    stock: dict[tuple[int, int], float] = defaultdict(float)
    for item in api.all("stock_list"):
        if item["purchase_order"] and item["supplier_part"]:
            stock[int(item["purchase_order"]), int(item["supplier_part"])] += item["qty"]
    sql = "select id, pack_quantity_native::float as pack from part_supplierpart"
    before = {r["id"]: r["pack"] for r in rows(sql, COPIES[Records.ORIGINAL])}
    found: Counter[tuple[bool, str]] = Counter()
    for (order, part), count in received.items():
        left = stock[order, part]
        size = packs[part]
        counted = (
            "units"
            if left == pytest.approx(count * size)
            else "packs"
            if left == pytest.approx(count)
            else "over"
            if left > count
            else "under"
        )
        found[before.get(part) != size, counted] += 1
    # Where the merger set the size, no stock fits a count of packs, and much is above it.
    assert found[True, "units"]
    assert found[True, "over"]
    assert not found[True, "packs"]
    # A few of the demo's own old receipts were booked in as packs. See docs/legacy-facts.md.
    assert found[False, "units"] > found[False, "packs"]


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
    for part in api.all("company_part_list"):
        assert part["on_order"] == pytest.approx(left.get(part["pk"], 0))
        units[part["part"]] += part["on_order"] * part["pack_quantity_native"]
        packs[part["part"]] += part["on_order"]
    on_order = {p["pk"]: p["oo"] for p in api.all("pt_mstr_list")}
    assert all(on_order[part] == pytest.approx(units[part]) for part in on_order)
    assert any(on_order[part] != pytest.approx(packs[part]) for part in on_order)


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
    # The merger restated some breaks for a pack, without changing what they mean.
    sql = (
        "select b.id, b.quantity::float as q, s.pack_quantity_native::float as pack"
        " from part_supplierpricebreak b join part_supplierpart s on s.id = b.part_id"
    )
    before = {r["id"]: r for r in rows(sql, COPIES[Records.ORIGINAL])}
    shown = {b["pk"]: b["quantity"] for b in api.all("company_price_break_list")}
    restated = [
        (before[r["id"]], r) for r in rows(sql)
        if r["id"] in before and before[r["id"]]["pack"] != r["pack"]
    ]  # fmt: skip
    assert restated
    assert any(old["q"] != new["q"] for old, new in restated)
    for old, new in restated:
        assert shown[new["id"]] == pytest.approx(new["q"])
        # A break from one piece becomes a break from one pack.
        assert old["q"] <= 1 or new["q"] * new["pack"] == pytest.approx(old["q"] * old["pack"])


# Stock


@probe
def in_stock_definition(api: Api) -> None:
    everything = one("select count(*) from stock_stockitem")
    expected = {r["id"] for r in rows(f"select s.id from stock_stockitem s where {IN_STOCK}")}
    assert 0 < len(expected) < everything
    assert api.count("stock_list") == everything
    assert api.count("stock_list", countable="true") == len(expected)
    assert api.count("stock_list", countable="false") == everything - len(expected)
    assert {key(item) for item in api.all("stock_list") if item["countable"]} == expected


@probe
def available_stock_statuses(api: Api) -> None:
    names = labels(api, "stock_cond_codes")
    available = {10: "OK", 50: "Attention needed", 55: "Damaged", 85: "Returned"}
    others = {60: "Destroyed", 65: "Rejected", 70: "Lost", 75: "Quarantined"}
    assert (available | others).items() <= names.items()
    rest = IN_STOCK.replace("and s.status in (10, 50, 55, 85)", "")
    assert rest != IN_STOCK
    eligible = {r["id"] for r in rows(f"select s.id from stock_stockitem s where {rest}")}
    kept: set[int] = set()
    left_out: set[int] = set()
    for item in api.all("stock_list"):
        if key(item) in eligible:
            (kept if item["countable"] else left_out).add(item["cond"])
    assert kept <= available.keys()
    assert left_out
    assert left_out <= others.keys()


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
        for r in rows(
            f"{DESCENDANTS} select t.root, sum(s.quantity)::float as total from tree t"
            f" join stock_stockitem s on s.part_id = t.id where t.root <> t.id and {IN_STOCK}"
            " group by t.root"
        )
    }
    assert below
    parts = api.all("pt_mstr_list")
    for part in parts:
        assert part["stk"] == pytest.approx(own.get(part["pk"], 0))
        assert part["stk_var"] == pytest.approx(below.get(part["pk"], 0))
        assert part["stk_all"] == pytest.approx(part["stk"] + part["stk_var"])
    with_own = sum(part["stk"] > 0 for part in parts)
    assert api.count("pt_mstr_list", has_stock="true") == with_own
    assert with_own < sum(part["stk_all"] > 0 for part in parts)


@probe
def part_unallocated_stock(api: Api) -> None:
    parts = api.all("pt_mstr_list")
    for part in parts:
        left = max(0, part["stk_all"] - part["res_wo"] - part["res_so"])
        assert part["free"] == pytest.approx(left)
    children: dict[int, list[Row]] = defaultdict(list)
    for part in parts:
        children[part["variant_of"]].append(part)

    def variants(pk: int) -> Iterator[Row]:
        for child in children[pk]:
            yield child
            yield from variants(child["pk"])

    compared = 0
    for part in parts:
        below = sum(v["res_wo"] + v["res_so"] for v in variants(part["pk"]))
        if below and part["free"] >= below:
            needs = api.get("pt_demand_get", id=part["pk"])
            assert needs["free"] == pytest.approx(part["free"] - below)
            compared += 1
    assert compared
    # Stock allocated to a transfer is still counted as unallocated.
    assert api.count("xfer_alloc_list")


@probe
def allocated_stock_filter(api: Api) -> None:
    matching = one(
        "select count(*) from stock_stockitem s where exists"
        " (select 1 from order_salesorderallocation a where a.item_id = s.id) or exists"
        " (select 1 from order_transferorderallocation a where a.item_id = s.id) or exists"
        " (select 1 from build_builditem b where b.stock_item_id = s.id)"
    )
    found = api.rows("stock_list", is_committed="true")
    assert len(found) == matching
    released = {key(item) for item in found if item["committed"] == 0}
    sent = {d["pk"] for d in api.all("despatch_list") if d["despatchDate"]}
    assert released & {
        m["stockItem"] for m in api.all("account_movement_list") if m["despatch"] in sent
    }
    # Every item with something still allocated matches the filter too.
    listed = {key(item) for item in found}
    assert {key(item) for item in api.all("stock_list") if item["committed"] > 0} <= listed


@probe
def low_stock_filter(api: Api) -> None:
    parts = api.all("pt_mstr_list")
    low = {p["pk"] for p in parts if p["min_stk"] > 0 and p["stk_all"] < p["min_stk"]}
    assert low
    assert any(p["min_stk"] == 0 for p in parts)
    assert {p["pk"] for p in api.rows("pt_mstr_list", low_stock="true")} == low


# Variants, categories and bins


@probe
def include_variants_defaults(api: Api) -> None:
    returned = (
        "select l.order_id as id, i.part_id as part from order_returnorderlineitem l"
        " join stock_stockitem i on i.id = l.item_id"
    )
    moved = (
        "select a.id, i.part_id as part from order_salesorderallocation a"
        " join stock_stockitem i on i.id = a.item_id"
    )
    stocked = "select id, part_id as part from stock_stockitem"
    ordered = "select order_id as id, part_id as part from order_salesorderlineitem"
    transferred = "select order_id as id, part_id as part from order_transferorderlineitem"
    for operation, name, default, sql in (
        ("stock_list", "include_variants", "true", stocked),
        ("account_order_list", "includeVariants", "false", ordered),
        ("account_return_list", "includeVariants", "false", returned),
        ("xfer_list", "include_variants", "false", transferred),
        ("account_movement_list", "includeVariants", "false", moved),
    ):  # fmt: skip
        exact = "count(distinct u.id) filter (where t.id = t.root)"
        (best,) = rows(
            f"{DESCENDANTS}, used as ({sql}) select t.root, count(distinct u.id) as every,"
            f" {exact} as exact from tree t join used u on u.part = t.id group by t.root"
            f" order by count(distinct u.id) - {exact} desc, t.root limit 1"
        )
        counts = {"true": best["every"], "false": best["exact"]}
        # Only useful evidence of a default where the two differ.
        assert counts["true"] != counts["false"], operation
        for value, expected in counts.items():
            sent = {"part": best["root"], name: value}
            assert api.count(operation, **sent) == expected, operation
        assert api.count(operation, part=best["root"]) == counts[default], operation
        assert api.count(operation, **{name: "false"}) == api.count(operation), operation


@probe
def variant_of_and_ancestor(api: Api) -> None:
    root = one(
        "select p.variant_of_id from part_part p join part_part c on c.variant_of_id = p.id"
        " where p.variant_of_id is not null order by 1 limit 1"
    )
    direct = {r["id"] for r in rows(f"select id from part_part where variant_of_id = {root}")}
    tree = {
        r["id"]
        for r in rows(f"{DESCENDANTS} select id from tree where root = {root} and id <> root")
    }
    assert direct < tree
    for name, expected in (("variant_of", direct), ("ancestor", tree)):
        assert {p["pk"] for p in api.rows("pt_mstr_list", **{name: root})} == expected


CONTAINERS = [
    # Operation of the contents, filter, contents table and column, container table
    ("stock_list", "bin", "stock_stockitem", "location_id", "stock_stocklocation"),
    ("pt_mstr_list", "cat", "part_part", "category_id", "part_partcategory"),
]


@probe
def contents_cascade(api: Api) -> None:
    for operation, name, table, column, containers in CONTAINERS:
        (best,) = rows(
            f"{TREE.format(containers)} select t.root, count(*) as every,"
            f" count(*) filter (where t.id = t.root) as direct from tree t"
            f" join {table} x on x.{column} = t.id group by t.root"
            " having count(*) filter (where t.id = t.root) > 0"
            " order by count(*) filter (where t.id <> t.root) desc, t.root limit 1"
        )
        assert best["every"] > best["direct"]
        assert api.count(operation, **{name: best["root"]}) == best["every"]
        assert api.count(operation, **{name: best["root"]}, cascade="false") == best["direct"]


@probe
def null_and_unknown_containers(api: Api) -> None:
    for operation, name, table, column, containers in CONTAINERS:
        everything = api.count(operation)
        without = one(f"select count(*) from {table} where {column} is null")
        assert without != everything
        assert api.count(operation, **{name: "null"}, cascade="false") == without
        assert api.count(operation, **{name: "null"}) == everything
        unknown = one(f"select max(id) + 1000 from {containers}")
        assert api.count(operation, **{name: unknown}) == everything


@probe
def tree_parent_is_direct(api: Api) -> None:
    for operation, table in (
        ("bin_list", "stock_stocklocation"),
        ("pt_cat_list", "part_partcategory"),
    ):
        (best,) = rows(
            f"{TREE.format(table)} select t.root, count(*) - 1 as every, (select count(*) from"
            f" {table} c where c.parent_id = t.root) as direct from tree t group by t.root"
            " order by 2 desc, 1 limit 1"
        )
        assert best["every"] > best["direct"]
        assert api.count(operation, parent=best["root"]) == best["direct"]
        assert api.count(operation, parent=best["root"], cascade="true") == best["every"]


@probe
def container_counts_include_children(api: Api) -> None:
    for operation, records, contents, levels, table, column in (
        ("bin_list", "stock_stocklocation", "item_count", "sublocations", "stock_stockitem",
         "location_id"),
        ("pt_cat_list", "part_partcategory", "parts", "subcats", "part_part", "category_id"),
    ):  # fmt: skip
        expected = {
            r["root"]: (r["contents"], r["levels"])
            for r in rows(
                f"{TREE.format(records)} select t.root, count(*) - 1 as levels, sum((select"
                f" count(*) from {table} x where x.{column} = t.id))::int as contents"
                " from tree t group by t.root"
            )
        }
        found = api.rows(operation, cascade="true")
        assert {key(r): (r[contents], r[levels]) for r in found} == expected


# Orders


@probe
def custom_statuses(api: Api) -> None:
    states = {
        (r["reference_status"], r["key"]): r
        for r in rows(
            "select reference_status, key, label, logical_key"
            " from common_inventreecustomuserstatemodel"
        )
    }
    for operation, status, listed, custom, label in (
        ("order_po_list", "PurchaseOrderStatus", "order_po_status_retrieve",
         "status_custom_key", "status_text"),
        ("account_order_list", "SalesOrderStatus", "account_order_status",
         "statusCustomKey", "statusText"),
    ):  # fmt: skip
        names = labels(api, listed)
        found = [r for r in api.all(operation) if (status, r[custom]) in states]
        assert found
        for record in found:
            state = states[status, record[custom]]
            assert record["status"] == state["logical_key"]
            assert record[label] == state["label"] == names[state["key"]]
        for record in api.all(operation):
            if record not in found:
                assert record[label] == names[record["status"]]


@probe
def status_filter_is_exact(api: Api) -> None:
    for operation, field, table, lines, line_field in (
        (*ORDERS["po"][:1], "status", ORDERS["po"][1], "order_po_line_list", "order_status"),
        (*ORDERS["so"][:1], "status", ORDERS["so"][1], "account_order_line_list", "orderStatus"),
        ("stock_list", "cond", "stock_stockitem", None, None),
    ):
        (used,) = rows(
            f"select status, status_custom_key as custom, count(*) as n from {table}"
            " where status_custom_key is not null and status_custom_key <> status"
            " group by 1, 2 order by 3 desc limit 1"
        )
        built_in = one(f"select count(*) from {table} where status = {used['status']}")
        assert api.count(operation, **{field: used["status"]}) == built_in - used["n"]
        assert api.count(operation, **{field: used["custom"]}) == used["n"]
        if lines and line_field:
            expected = one(
                f"select count(*) from {table}lineitem l"
                f" join {table} o on o.id = l.order_id where o.status = {used['status']}"
            )
            assert expected
            assert api.count(lines, **{line_field: used["status"]}) == expected
            assert api.count(lines, **{line_field: used["custom"]}) == 0


@probe
def status_codes_by_order_type(api: Api) -> None:
    for name, label, listed in (
        ("po", "Placed", labels(api, "order_po_status_retrieve")),
        ("so", "Shipped", labels(api, "account_order_status")),
        ("ro", "In Progress", labels(api, "account_return_status")),
        ("transfer", "Issued", transfer_labels(api)),
    ):
        assert listed[20] == label
        operation, _ = ORDERS[name]
        field = "state" if name == "transfer" else "status"
        assert any(r[field] == 20 for r in api.all(operation)), operation
    assert labels(api, "account_order_status")[15] == "In Progress"


@probe
def outstanding_orders(api: Api) -> None:
    for name, codes in OPEN.items():
        operation, table = ORDERS[name]
        found = one(f"select count(*) from {table} where status in {codes}")
        assert 0 < found < api.count(operation)
        assert api.count(operation, outstanding="true") == found
    shipped = api.rows("account_order_list", outstanding="true")
    assert "Shipped" in {order["statusText"] for order in shipped}


@probe
def unreceived_lines_are_open_only(api: Api) -> None:
    lines = "order_purchaseorderlineitem l join order_purchaseorder o on o.id = l.order_id"
    full = one(f"select count(*) from {lines} where l.received >= l.quantity")
    short = one(f"select count(*) from {lines} where l.received < l.quantity")
    still_open = one(
        f"select count(*) from {lines} where l.received < l.quantity and o.status in {OPEN['po']}"
    )
    assert still_open < short
    assert api.count("order_po_line_list", received="true") == full
    assert api.count("order_po_line_list", received="false") == still_open


@probe
def date_filters_are_exclusive(api: Api) -> None:
    old = {"before": "_before", "after": "_after"}
    new = {"before": "Before", "after": "After"}
    tested = set()
    for name, (operation, table) in ORDERS.items():
        sales = name in ("so", "ro")
        for prefix, public, column in (
            ("created", "entered", "creation_date"),
            ("target_date", "promised", "target_date"),
            ("start_date", "startDate", "start_date"),
            ("completed", "completed", "shipment_date" if name == "so" else "complete_date"),
        ):
            days = rows(
                f"select {column}::text as day, count(*) from {table} where {column} is not null"
                " group by 1 order by 2 desc, 1 limit 1"
            )
            if not days:
                continue
            day = days[0]["day"]
            for suffix, sign in (("before", "<"), ("after", ">")):
                expected = one(f"select count(*) from {table} where {column} {sign} '{day}'")
                parameter = public + new[suffix] if sales else prefix + old[suffix]
                sent = {parameter: day_first(day) if sales else day}
                assert api.count(operation, **sent) == expected, sent
            tested.add((sales, prefix))
    assert len(tested) == 8


@probe
def sales_completed_date(api: Api) -> None:
    assert not any("complete" in name for order in api.all("account_order_list") for name in order)
    for name, column, before, after in (
        ("so", "shipment_date", "completedBefore", "completedAfter"),
        ("po", "complete_date", "completed_before", "completed_after"),
    ):
        operation, table = ORDERS[name]
        day = one(
            f"select (percentile_disc(0.5) within group (order by {column}))::text from {table}"
        )
        for parameter, sign in ((before, "<"), (after, ">")):
            expected = one(f"select count(*) from {table} where {column} {sign} '{day}'")
            assert expected
            sent = {parameter: day_first(day) if name == "so" else day}
            assert api.count(operation, **sent) == expected


PO = ("order_po_list", "order_po_line_list", "order_po_extra_line_list")
SO = ("account_order_list", "account_order_line_list", "account_order_charge_list")


def _added_up(api: Api, sales: bool, *, discounted: bool = True) -> dict[int, float]:
    """Each order's goods and charges added up, for orders with one currency throughout."""
    orders, lines, charges = SO if sales else PO
    quantity, currency = ("qty", "Currency") if sales else ("quantity", "_currency")
    totals: dict[int, float] = defaultdict(float)
    currencies: dict[int, set[str]] = defaultdict(set)
    for operation, price in (
        (lines, "unitPrice" if sales else "purchase_price"),
        (charges, "unitPrice" if sales else "price"),
    ):
        for line in api.all(operation):
            if line[price]:
                off = line["discount"] if discounted else 0
                totals[line["order"]] += line[quantity] * line[price] * (1 - off / 100)
                currencies[line["order"]].add(line[f"{price}{currency}"])
    own = {o["pk"]: o["orderCurrency" if sales else "order_currency"] for o in api.all(orders)}
    return {pk: total for pk, total in totals.items() if currencies[pk] == {own[pk]}}


def _wrong(api: Api, sales: bool, totals: dict[int, float]) -> set[int]:
    orders, _, _ = SO if sales else PO
    shown = {o["pk"]: o["orderTotal" if sales else "total_price"] for o in api.all(orders)}
    return {pk for pk, total in totals.items() if shown[pk] != pytest.approx(total, abs=0.01)}


@probe
def line_prices_before_discount(api: Api) -> None:
    discounted = 0
    for line in api.all("order_po_line_list"):
        if line["purchase_price"]:
            after = line["quantity"] * line["purchase_price"] * (1 - line["discount"] / 100)
            assert line["total_price"] == pytest.approx(after, abs=0.01)
            discounted += line["discount"] > 0
    assert discounted
    assert not _wrong(api, True, _added_up(api, True))
    assert _wrong(api, True, _added_up(api, True, discounted=False))


@probe
def extra_lines(api: Api) -> None:
    for sales, quantity, done, count, finished in (
        (False, "quantity", "received", "line_items", "completed_lines"),
        (True, "qty", "qtyDespatched", "lineCount", "linesDone"),
    ):
        orders, lines, charges = SO if sales else PO
        totals = _added_up(api, sales)
        price = "unitPrice" if sales else "price"
        assert {line["order"] for line in api.all(charges) if line[price]} & set(totals)
        assert not _wrong(api, sales, totals)
        goods = Counter(line["order"] for line in api.all(lines))
        complete = Counter(line["order"] for line in api.all(lines) if line[done] >= line[quantity])
        for order in api.all(orders):
            assert order[count] == goods[order["pk"]]
            assert order[finished] == complete[order["pk"]]


@probe
def sales_line_allocated(api: Api) -> None:
    allocated = {
        r["line_id"]: r["total"]
        for r in rows(
            "select line_id, sum(quantity)::float as total"
            " from order_salesorderallocation group by 1"
        )
    }
    virtual = {part["pk"] for part in api.all("pt_mstr_list") if part["virtual"]}
    sent = {True: 0, False: 0}
    for line in api.all("account_order_line_list"):
        assert line["qtyReserved"] == pytest.approx(allocated.get(line["pk"], 0))
        is_virtual = line["part"] in virtual
        if is_virtual:
            assert line["qtyReserved"] == 0
        else:
            assert line["qtyReserved"] >= line["qtyDespatched"]
        sent[is_virtual] += line["qtyDespatched"] > 0
    assert all(sent.values())


@probe
def despatched_items(api: Api) -> None:
    records = {
        r["shipment_id"]: (r["records"], r["quantity"])
        for r in rows(
            "select shipment_id, count(*) as records, sum(quantity)::float as quantity"
            " from order_salesorderallocation where shipment_id is not null group by 1"
        )
    }
    for despatch in api.all("despatch_list"):
        assert despatch["allocatedItems"] == records.get(despatch["pk"], (0, 0))[0]
    assert any(count != quantity for count, quantity in records.values())


# Text


@probe
def text_matching(api: Api) -> None:
    name = one("select name from company_company where name ~ '^[A-Za-z]{5,}$' order by id limit 1")
    sku = one(
        'select "SKU" from part_supplierpart where "SKU" ~ \'^[A-Za-z]{2}[A-Za-z0-9-]{5,}$\''
        " order by id limit 1"
    )
    for operation, field, value in (
        ("company_list", "name", name),
        ("company_part_list", "SKU", sku),
    ):
        assert api.count(operation, **{field: value}) > 0
        assert api.count(operation, **{field: value.swapcase()}) == 0
        assert api.count(operation, **{field: value[:-1]}) == 0
        assert api.count(operation, search=value[:-1].swapcase()) > 0
    for operation, column, table in (
        ("company_list", "name", "company_company"),
        ("company_part_list", "description", "part_supplierpart"),
        ("pt_mstr_list", "name", "part_part"),
        ("stock_list", "batch", "stock_stockitem"),
        ("order_po_list", "description", "order_purchaseorder"),
        ("account_order_list", "description", "order_salesorder"),
    ):
        value = one(
            f"select {column} from {table} where {column} ~ '[A-Za-z]{{4}}' order by id limit 1"
        )
        word = max(value.replace(",", " ").split(), key=len)
        assert api.count(operation, search=word[1:].swapcase()) > 0, operation
        assert api.count(operation, search=f"{word} zzqqxx") == 0, operation


# Endpoints that look like the ones above


@probe
def allocation_kinds(api: Api) -> None:
    held = {}
    for operation, table, field, column in (
        ("wo_issue_list", "build_builditem", "stock_item", "stock_item_id"),
        ("account_movement_list", "order_salesorderallocation", "stockItem", "item_id"),
        ("xfer_alloc_list", "order_transferorderallocation", "stock_item", "item_id"),
    ):
        expected = {r["id"]: r["item"] for r in rows(f"select id, {column} as item from {table}")}
        assert {key(r): int(r[field]) for r in api.all(operation)} == expected
        held[operation] = set(expected.values())
    for operation, items in held.items():
        assert items - set().union(*(other for name, other in held.items() if name != operation))
    item, used = Counter(r["stock_item"] for r in api.all("wo_issue_list")).most_common(1)[0]
    assert api.count("wo_issue_list", stock_item=item) == used
    sent = {d["pk"] for d in api.all("despatch_list") if d["despatchDate"]}
    assert any(movement["despatch"] in sent for movement in api.all("account_movement_list"))


@probe
def build_part_meanings(api: Api) -> None:
    made = {r["id"]: r["part_id"] for r in rows("select id, part_id from build_build")}
    assert {r["pk"]: r["part"] for r in api.all("wo_mstr_list")} == made
    components = {
        r["id"]: r["component"]
        for r in rows(
            "select l.id, i.sub_part_id as component from build_buildline l"
            " join part_bomitem i on i.id = l.bom_item_id"
        )
    }
    assert {r["pk"]: r["part"] for r in api.all("wo_det_list")} == components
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
        orders, needed = (sum(v == part for v in m.values()) for m in (made, components))
        differing += orders != needed
        assert api.count("wo_mstr_list", part=part) == orders
        assert api.count("wo_det_list", part=part) == needed
    assert differing
    other = [r for r in allocations if r["part"] != r["component"]]
    assert other
    for part in {r[name] for r in other for name in ("part", "component")}:
        expected = sum(r["part"] == part for r in allocations)
        assert api.count("wo_issue_list", part=part) == expected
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
    found = {r["pk"]: (r["asm"], r["comp"]) for r in api.all("ps_mstr_list")}
    assert found == {id_: (r["part_id"], r["sub_part_id"]) for id_, r in lines.items()}
    parents: dict[int, set[int]] = defaultdict(set)
    for r in rows(f"{DESCENDANTS} select root, id from tree where root <> id"):
        parents[r["id"]].add(r["root"])
    replaced = defaultdict(set)
    substitutes = rows("select id, bom_item_id, part_id from part_bomitemsubstitute")
    assert {r["pk"]: (r["bom_item"], r["part"]) for r in api.all("ps_sub_list")} == {
        r["id"]: (r["bom_item_id"], r["part_id"]) for r in substitutes
    }
    for r in substitutes:
        replaced[r["part_id"]].add(r["bom_item_id"])
        assert r["part_id"] != lines[r["bom_item_id"]]["sub_part_id"]
        expected = len([s for s in substitutes if s["part_id"] == r["part_id"]])
        assert api.count("ps_sub_list", part=r["part_id"]) == expected

    def listed(**query: int) -> set[int]:
        return {r["pk"] for r in api.rows("ps_mstr_list", **query)}

    inherits = [
        (part, extra)
        for part in sorted(parents)
        if (
            extra := {
                i for i, r in lines.items() if r["part_id"] in parents[part] and r["inherited"]
            }
        )
    ]
    assert inherits
    for part, extra in inherits[:5]:
        own = {i for i, r in lines.items() if r["part_id"] == part}
        assert listed(asm=part) == own | extra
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
        assert (variant | replaced[part]) - direct
        assert listed(uses=part) == direct | variant | replaced[part]


@probe
def build_quantities(api: Api) -> None:
    orders = {r["pk"]: r for r in api.all("wo_mstr_list")}
    structure = {r["pk"]: r for r in api.all("ps_mstr_list")}
    adjusted = multiplied = 0
    different = []
    # The server updates open works orders when a structure changes, but not closed ones.
    for line in api.all("wo_det_list"):
        order, item = orders[line["wo"]], structure[line["bom_item"]]
        if order["status"] not in (10, 20, 25):
            continue
        plain = item["qty_per"] * item["piece_count"] * order["qty"]
        needed = plain * (1 + item["attrition"] / 100) + item["setup_quantity"]
        if step := item["rounding_multiple"]:
            needed = -(-round(needed / step, 6) // 1) * step
        if line["qty"] != pytest.approx(needed, abs=1e-3):
            different.append(line["pk"])
        adjusted += line["qty"] > plain + 1e-3
        multiplied += line["qty"] != item["qty_per"]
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
    partly = [o for o in orders.values() if 0 < o["qty_done"] < o["qty"]]
    assert partly
    assert all(o["qty_done"] == o["qty"] for o in orders.values() if o["status"] == 40)
    # Finished stock can be split or changed later, so a few orders differ from their stock.
    matching = sum(o["qty_done"] == pytest.approx(made.get(o["pk"], 0)) for o in partly)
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
    complete = {o["pk"] for o in api.all("wo_mstr_list") if o["status"] == 40}
    lines = api.all("wo_det_list")
    for line in lines:
        assert line["res"] == pytest.approx(current.get(line["pk"], 0))
    used = [line for line in lines if line["wo"] in complete and line["used"] > 0]
    assert used
    assert all(line["res"] == 0 for line in used)
    done = [line for line in lines if line["qty"] - line["used"] <= line["res"] + 1e-6]
    assert len(done) != sum(line["res"] > 0 for line in lines)
    assert api.count("wo_det_list", allocated="true") == len(done)
    assert api.count("wo_det_list", allocated="false") == len(lines) - len(done)
    # Lines that are partly used and partly allocated show that the two do not overlap.
    mixed = [line for line in lines if line["used"] > 0 and line["res"] > 0]
    assert any(line["used"] > line["res"] for line in mixed)


@probe
def build_statuses(api: Api) -> None:
    names = labels(api, "wo_status")
    expected = {20: "Production", 30: "Cancelled", 40: "Complete"}
    assert expected.items() <= names.items()
    orders = api.all("wo_mstr_list")
    for code, label in expected.items():
        found = {
            o["status_text"]
            for o in orders
            if o["status"] == code and o["status_custom_key"] in (None, code)
        }
        assert found == {label}
        matching = one(f"select count(*) from build_build where status = {code}")
        assert api.count("wo_mstr_list", status=code) == matching
    for other in (
        labels(api, "order_po_status_retrieve"),
        labels(api, "account_order_status"),
        labels(api, "account_return_status"),
        transfer_labels(api),
    ):
        assert (other[30], other[40]) == ("Complete", "Cancelled")
    active = {code for code, label in names.items() if label in ("Pending", "On Hold")} | {20}
    matching = sum(o["status"] in active for o in orders)
    assert 0 < matching < len(orders)
    assert api.count("wo_mstr_list", outstanding="true") == matching


@probe
def status_lookups(api: Api) -> None:
    every = api.get("generic_status_retrieve_all")
    single = {
        "BuildStatus": "wo_status",
        "PurchaseOrderStatus": "order_po_status_retrieve",
        "SalesOrderStatus": "account_order_status",
        "ReturnOrderStatus": "account_return_status",
        "ReturnOrderLineStatus": "account_return_line_status",
        "StockStatus": "stock_cond_codes",
    }
    # Only names that the server listed. It answers others with an error and records it.
    assert set(single) <= set(every)
    for name, operation in single.items():
        body = api.get(operation)
        assert body["status_class"] == name
        assert api.get("generic_status_retrieve", statusmodel=name) == body
    custom = api.all("generic_status_custom_list")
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
    for operation, table in (
        ("pricing_internal_price_list", "part_partinternalpricebreak"),
        ("pricing_sale_price_list", "part_partsellpricebreak"),
    ):
        expected = {
            r["id"]: (r["part_id"], r["price"])
            for r in rows(f"select id, part_id, price::float as price from {table}")
        }
        found = {r["pk"]: (r["part"], float(r["price"])) for r in api.all(operation)}
        assert found.keys() == expected.keys()
        for pk, (part, price) in found.items():
            assert (part, pytest.approx(price)) == expected[pk]
        counts = Counter(part for part, _ in expected.values())
        # The number is also a supplier part ID, of a part with a different number of breaks.
        telling = [p for p in counts if p in supplier and counts[supplier[p]] != counts[p]]
        assert telling
        for part in telling[:5]:
            assert api.count(operation, part=part) == counts[part]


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
        found = api.get("pricing_part_retrieve", id=r["part_id"])
        assert float(found["overall_min"]) == pytest.approx(r["low"], abs=1e-4)
    kinds = ("bom_cost", "purchase_cost", "internal_cost", "supplier_price", "variant_cost")
    columns = [
        f"{name}_{end}" for name in (*kinds, "overall", "sale_price") for end in ("min", "max")
    ]
    parts = {p["pk"]: p for p in api.all("pt_mstr_list")}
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
    mixed = " or ".join(f"({c} is not null and {c}_currency <> currency)" for c in columns)
    assert one(f"select count(*) from part_partpricing where {mixed}") == 0
    assert one(
        "select count(*) from part_partpricing p join part_partinternalpricebreak b"
        " on b.part_id = p.part_id where b.price_currency <> p.currency"
    )


@probe
def exchange_rates(api: Api) -> None:
    body = api.get("currency_exchange_retrieve")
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
    for operation, table in (
        ("parameter_list", "part_partparameter"),
        ("note_list", "common_note"),
    ):
        expected = {
            r["id"]: (r["type"], r["model_id"])
            for r in rows(
                "select x.id, c.app_label || '.' || c.model as type, x.model_id"
                f" from {table} x join django_content_type c on c.id = x.model_type_id"
            )
        }
        assert {r["pk"]: (r["model_type"], r["model_id"]) for r in api.all(operation)} == expected
        kinds = defaultdict(set)
        for kind, record in expected.values():
            kinds[record].add(kind)
        kind, record = next(iter(expected.values()))
        if operation == "parameter_list":
            record = min(n for n, k in kinds.items() if len(k) > 1)
            kind = min(kinds[record])
        else:
            # An ID with a note is also the ID of a part, which that note is not about.
            parts = {p["pk"] for p in api.all("pt_mstr_list")}
            assert any(n in parts and k != "part.part" for k, n in expected.values())
        by_id = sum(n == record for _, n in expected.values())
        by_both = list(expected.values()).count((kind, record))
        assert api.count(operation, model_id=record) == by_id
        assert api.count(operation, model_id=record, model_type=kind) == by_both
        if operation == "parameter_list":
            assert by_both < by_id


@probe
def parameter_values(api: Api) -> None:
    templates = {t["pk"]: t for t in api.all("parameter_template_list")}
    assert not any("data" in t or "value" in t for t in templates.values())
    scaled = empty = 0
    for p in api.all("parameter_list"):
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
    category = {p["pk"]: p["cat"] for p in api.all("pt_mstr_list")}
    values = defaultdict(set)
    for p in api.all("parameter_list"):
        if p["model_type"] == "part.part":
            values[category[p["model_id"]], p["template"]].add(p["data"])
    assert any(
        values[r["cat"], r["template"]] - {r["default_value"]} for r in api.all("pt_cat_param_list")
    )


@probe
def project_code_ids(api: Api) -> None:
    codes = {r["id"]: r["code"] for r in rows("select id, code from common_projectcode")}
    assert {r["pk"]: r["code"] for r in api.all("project_code_list")} == codes
    for operation, table in (*ORDERS.values(), ("wo_mstr_list", "build_build")):
        sales = operation.startswith("account")
        field, label = (
            ("projectCode", "projectCodeLabel") if sales else ("project_code", "project_code_label")
        )
        expected = {
            r["id"]: r["project_code_id"] for r in rows(f"select id, project_code_id from {table}")
        }
        records = api.all(operation)
        assert {key(r): int(r[field]) if r[field] else None for r in records} == expected
        for r in records:
            if r[field] is not None:
                assert r[label] == codes[int(r[field])]
        used = Counter(code for code in expected.values() if code)
        assert used, operation
        code, count = used.most_common(1)[0]
        assert count < len(records)
        assert api.count(operation, **{field: code}) == count


@probe
def unit_lists(api: Api) -> None:
    custom = {u["name"] for u in api.all("units_list")}
    assert custom == {r["name"] for r in rows("select name from common_customunit")}
    assert custom < set(api.get("units_all_retrieve")["available_units"])
