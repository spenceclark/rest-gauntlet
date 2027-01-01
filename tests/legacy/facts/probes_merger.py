"""What the merger did to the records, one probe for each fact.

Examples are found by their structure, so this file names no record and no text of one.
"""

from collections import Counter, defaultdict
from datetime import datetime

import pytest

from rest_gauntlet.legacy.fixture import COPIES
from rest_gauntlet.legacy.profiles import Records

from .probes_contract import ISO
from .survey import Api, Row, one, probe, rows

COMPLETE, CANCELLED, QUARANTINED = 30, 40, 75


def iso(date: str) -> str:
    return datetime.strptime(date, "%d/%m/%Y").date().isoformat()


def pairs(api: Api) -> list[tuple[Row, Row]]:
    """The account in use and the older one, for each tax ID that two companies have."""
    found = defaultdict(list)
    for company in api.all("company_list"):
        if company["tax_id"]:
            found[company["tax_id"]].append(company)
    shared = [sorted(c, key=lambda c: not c["active"]) for c in found.values() if len(c) > 1]
    assert shared
    assert all([c["active"] for c in companies] == [True, False] for companies in shared)
    return [(current, older) for current, older in shared]


@probe
def customer_accounts(api: Api) -> None:
    notes = api.rows("note_list", model_type="company.company")
    every = api.all("account_order_list")
    for current, older in pairs(api):
        assert current["is_customer"]
        assert older["is_customer"]
        assert older["name"].upper() == older["name"]
        assert " " not in older["name"]
        by_name = api.rows("company_list", search=current["name"])
        assert [c["pk"] for c in by_name] == [current["pk"]]
        by_tax_id = api.rows("company_list", search=current["tax_id"])
        assert {c["pk"] for c in by_tax_id} == {current["pk"], older["pk"]}
        dates = {}
        for account in (current, older):
            listed = {o["pk"] for o in api.rows("account_order_list", accountRef=account["pk"])}
            own = [o for o in every if o["accountRef"] == account["pk"]]
            assert listed == {o["pk"] for o in own}
            dates[account["pk"]] = [iso(o["enteredDate"]) for o in own]
        assert max(dates[older["pk"]]) < min(dates[current["pk"]])
        assert any(n["model_id"] == current["pk"] and older["name"] in n["content"] for n in notes)


@probe
def similar_company_names(api: Api) -> None:
    customers = [c for c in api.all("company_list") if c["is_customer"] and c["tax_id"]]
    orders = Counter(o["accountRef"] for o in api.all("account_order_list"))
    alike = [
        (a, b)
        for a in customers
        for b in customers
        if a["active"] and b["active"] and a["pk"] != b["pk"] and a["name"] in b["name"]
    ]
    assert alike
    for a, b in alike:
        assert a["tax_id"] != b["tax_id"]
        assert orders[a["pk"]]
        assert orders[b["pk"]]
    for current, older in pairs(api):
        words = {w for w in current["name"].lower().split() if len(w) > 2}
        assert not any(word in older["name"].lower() for word in words)


@probe
def orders_entered_again(api: Api) -> None:
    orders = {o["orderNo"]: o for o in api.all("account_order_list")}
    replaced = [
        (o, orders[word])
        for o in orders.values()
        if o["status"] == CANCELLED
        for word in o["description"].split()
        if word in orders and word != o["orderNo"]
    ]
    assert replaced
    for old, new in replaced:
        assert old["accountOrderNo"]
        assert new["accountOrderNo"] == ""
        assert old["accountRef"] == new["accountRef"]
        assert old["despatchesSent"] == 0
        assert new["despatchesSent"] > 0
        assert old["orderTotal"] != new["orderTotal"]
    lines: dict[int, Counter[int]] = defaultdict(Counter)
    for line in api.all("account_order_line_list"):
        lines[line["order"]][line["part"]] += line["qty"]
    assert all(lines[old["pk"]].keys() & lines[new["pk"]].keys() for old, new in replaced)
    assert any(lines[old["pk"]] != lines[new["pk"]] for old, new in replaced)


@probe
def part_consignments(api: Api) -> None:
    despatches = defaultdict(list)
    for despatch in api.all("despatch_list"):
        despatches[despatch["order"]].append(despatch)
    several, other = 0, []
    for order in api.all("account_order_list"):
        own = despatches[order["pk"]]
        sent = [iso(d["despatchDate"]) for d in own if d["despatchDate"]]
        assert order["despatchCount"] == len(own)
        assert order["despatchesSent"] == len(sent)
        if len(set(sent)) > 1 and len(sent) == len(own) and order["despatchDate"]:
            several += 1
            if iso(order["despatchDate"]) != max(sent):
                other.append(order["pk"])
    assert several
    assert len(other) <= 1  # "Normally". See docs/legacy-facts.md.
    assert any(len({d["trackingNumber"] for d in own}) > 1 for own in despatches.values())
    assert any(
        order["despatchCount"] > order["despatchesSent"] for order in api.all("account_order_list")
    )


@probe
def delivery_dates(api: Api) -> None:
    table = "order_salesordershipment"
    for name, column in (("isDespatched", "shipment_date"), ("isDelivered", "delivery_date")):
        for value, test in (("true", "is not null"), ("false", "is null")):
            expected = one(f"select count(*) from {table} where {column} {test}")
            assert expected
            assert api.count("despatch_list", **{name: value}) == expected
    unrecorded = [d for d in api.all("despatch_list") if d["despatchDate"] and not d["podDate"]]
    notes = defaultdict(list)
    for note in api.rows("note_list", model_type="order.salesorder"):
        notes[note["model_id"]].append(note["content"])
    confirmed = [
        d
        for d in unrecorded
        if d["trackingNumber"] and any(d["trackingNumber"] in text for text in notes[d["order"]])
    ]
    assert 0 < len(confirmed) < len(unrecorded)
    # For others there is no note at all.
    assert any(d["order"] not in notes for d in unrecorded)


@probe
def orders_closed_short(api: Api) -> None:
    for orders, lines, charges, names in (
        (
            "order_po_list",
            "order_po_line_list",
            "order_po_extra_line_list",
            ("quantity", "received", "purchase_price", "total_price", "line_items",
             "completed_lines", "order_currency", "quantity", "price"),
        ),
        (
            "account_order_list",
            "account_order_line_list",
            "account_order_charge_list",
            ("qty", "qtyDespatched", "unitPrice", "orderTotal", "lineCount", "linesDone",
             "orderCurrency", "qty", "unitPrice"),
        ),
    ):  # fmt: skip
        quantity, supplied, price, total, count, done, currency, size, charge = names
        complete = {o["pk"]: o for o in api.all(orders) if o["status"] == COMPLETE}
        by_order = defaultdict(list)
        for line in api.all(lines):
            by_order[line["order"]].append(line)
        extra: dict[int, float] = defaultdict(float)
        foreign = set()
        suffix = "_currency" if "_" in price else "Currency"
        for line in api.all(charges):
            extra[line["order"]] += line[size] * (line[charge] or 0) * (1 - line["discount"] / 100)
            if line[f"{charge}{suffix}"] != complete.get(line["order"], {}).get(currency):
                foreign.add(line["order"])
        short = [pk for pk in complete if any(r[supplied] < r[quantity] for r in by_order[pk])]
        assert short
        telling = 0
        for pk in short:
            order, own = complete[pk], by_order[pk]
            assert order[done] < order[count]
            if pk in foreign or any(
                r[price] and r[f"{price}{suffix}"] != order[currency] for r in own
            ):
                continue
            ordered, sent = (
                extra[pk] + sum(r[field] * (r[price] or 0) * (1 - r["discount"] / 100) for r in own)
                for field in (quantity, supplied)
            )
            if ordered == pytest.approx(sent, abs=0.01):
                continue
            assert float(order[total]) == pytest.approx(ordered, abs=0.01), (orders, pk)
            telling += 1
        assert telling


@probe
def shared_skus(api: Api) -> None:
    offers = defaultdict(list)
    for part in api.all("company_part_list"):
        offers[part["SKU"]].append(part)
    shared = {sku: found for sku, found in offers.items() if len(found) > 1}
    assert shared
    priced = defaultdict(set)
    for price in api.all("company_price_break_list"):
        priced[price["part"]].add((price["price_currency"], price["price"]))
    currencies = 0
    for sku, found in shared.items():
        assert len({p["supplier"] for p in found}) == len(found)
        assert len({p["pack_quantity_native"] for p in found}) > 1
        assert {p["pk"] for p in api.rows("company_part_list", SKU=sku)} == {p["pk"] for p in found}
        prices = [priced[p["pk"]] for p in found]
        assert prices[0] != prices[1]
        currencies += {c for c, _ in prices[0]} != {c for c, _ in prices[1]}
    assert currencies
    # The same is true of the SKUs shown on purchase order lines and stock.
    for operation, field in (("order_po_line_list", "sku"), ("stock_list", "SKU")):
        assert any(r[field] in shared for r in api.all(operation))


@probe
def bin_names(api: Api) -> None:
    bins = api.all("bin_list")
    assert len({b["full_path"] for b in bins}) == len(bins)
    names = Counter(b["name"] for b in bins)
    same = [name for name, count in names.items() if count > 1]
    assert same
    held = {item["bin"] for item in api.all("stock_list")}
    for name in same:
        found = api.rows("bin_list", name=name)
        assert len(found) == names[name]
        assert all(b["rec_id"] in held for b in found)


@probe
def quarantined_stock(api: Api) -> None:
    codes = {v["key"]: v["label"] for v in api.get("stock_cond_codes")["values"].values()}
    assert codes[QUARANTINED] == "Quarantined"
    stock = api.all("stock_list")
    held = [s for s in stock if s["cond"] == QUARANTINED]
    assert held
    assert not any(s["countable"] for s in held)
    placed = [s for s in held if s["bin"] and s["qty"] > 0]
    assert len(placed) > len(held) / 2
    usable: dict[int, float] = defaultdict(float)
    for item in stock:
        if item["countable"]:
            usable[int(item["part"])] += item["qty"]
    parts = {p["pk"]: p for p in api.all("pt_mstr_list")}
    affected = {int(s["part"]) for s in placed}
    for part in affected:
        assert parts[part]["stk"] == pytest.approx(usable[part])
    # Lines of product structures and orders show a part's stock too, without what it reserved.
    for operation, field, part_field in (
        ("ps_mstr_list", "avail", "comp"),
        ("account_order_line_list", "availableStock", "part"),
        ("wo_det_list", "avail", "part"),
    ):
        seen = [r for r in api.all(operation) if r[part_field] in affected]
        assert seen
        assert all(r[field] <= usable[r[part_field]] + 1e-6 for r in seen), operation
    everything = Counter(s["bin"] for s in stock if s["bin"])
    leaves = [b for b in api.all("bin_list") if b["sublocations"] == 0]
    bins = {s["bin"] for s in placed}
    assert bins & {b["rec_id"] for b in leaves}
    assert all(b["item_count"] == everything[b["rec_id"]] for b in leaves)


@probe
def audit_log_gaps(api: Api) -> None:
    log = api.all("audit_list")
    created = {(e["model_type"], e["object_pk"]) for e in log if e["action_label"] == "create"}
    orders = {str(o["pk"]): o for o in api.all("account_order_list")}
    stock = {s["rec_id"]: s for s in api.all("stock_list")}
    assert any(("order.salesorder", pk) not in created for pk in orders)
    # A copy without the merger has the same entries of creation, so the merger left none.
    there = rows(
        "select object_pk from audit_auditlogentry e join django_content_type c"
        " on c.id = e.content_type_id where e.action = 0 and c.model = 'salesorder'",
        COPIES[Records.ORIGINAL],
    )
    assert {r["object_pk"] for r in there} == {
        pk for model, pk in created if model == "order.salesorder"
    }
    last: dict[str, int] = {}
    for entry in sorted(log, key=lambda e: int(e["pk"])):
        if entry["model_type"] == "stock.stockitem" and "status" in (entry["changes"] or {}):
            last[entry["object_pk"]] = entry["changes"]["status"][1]
    assert any(
        pk in stock and code not in (stock[pk]["cond"], stock[pk]["cond_ext"])
        for pk, code in last.items()
    )
    dated = 0
    for entry in log:
        if entry["model_type"] == "order.salesorder" and entry["changes"]:
            assert not entry["changes"].keys() & {"accountRef", "enteredDate", "despatchDate"}
            for name in ("creation_date", "target_date", "shipment_date"):
                for value in entry["changes"].get(name, ()):
                    if value and value != "None":
                        assert ISO.fullmatch(value)
                        dated += 1
    assert dated
