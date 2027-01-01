"""Compares the two copies and writes ../lock.json: uv run python fixture/legacy/recipe/record.py

Run it after `legacy build modified`, only when the recipe changed on purpose. It reads both
copies and writes table fingerprints and totals, never a row, because the repository is public.
"""

import hashlib
import json
from collections.abc import Callable
from typing import Any

from rest_gauntlet.legacy.fixture import COPIES, LOCK, RECIPE, Copy, expected, fingerprints, psql
from rest_gauntlet.legacy.profiles import Records

ORIGINAL, MODIFIED = COPIES[Records.ORIGINAL], COPIES[Records.MODIFIED]
type Row = dict[str, Any]
type Rows = dict[int, Row]


def read(copy: Copy, table: str) -> Rows:
    text = psql(copy, f'SELECT to_jsonb(t) FROM public."{table}" t')
    return {row["id"]: row for row in map(json.loads, text.splitlines())}


def coverage(old: dict[str, Rows], new: dict[str, Rows]) -> dict[str, dict[str, list[int]]]:
    """For each change, how many records it touched, and out of how many of that kind."""

    def added(table: str, test: Callable[[Row], bool] = lambda row: True) -> list[int]:
        rows = [row for pk, row in new[table].items() if pk not in old[table] and test(row)]
        return [len(rows), len(old[table])]

    def edited(table: str, test: Callable[[Row, Row], bool]) -> list[int]:
        both = [(row, new[table][pk]) for pk, row in old[table].items() if pk in new[table]]
        return [sum(test(before, after) for before, after in both), len(old[table])]

    company, sale, line = "company_company", "order_salesorder", "order_salesorderlineitem"
    shipment, purchase_line = "order_salesordershipment", "order_purchaseorderlineitem"
    customers = sum(row["is_customer"] for row in old[company].values())
    accounts = {pk for pk, row in new[company].items() if row["is_customer"] and not row["active"]}

    def moved(to_old_account: bool) -> list[int]:
        return edited(
            sale,
            lambda a, b: (
                a["customer_id"] != b["customer_id"]
                and (b["customer_id"] in accounts) is to_old_account
            ),
        )

    def short(table: str) -> list[int]:
        price = "purchase_price" if table == purchase_line else "sale_price"
        return edited(table, lambda a, b: a["quantity"] < b["quantity"] and a[price] == b[price])

    def dates_lost(a: Row, b: Row) -> bool:
        return a["delivery_date"] is not None and b["delivery_date"] is None

    sales = {row["id"] for row in old[sale].values()}
    return {
        "split-accounts": {"customers": [len(accounts), customers], "sales orders": moved(True)},
        "sister-companies": {
            "customers": [added(company, lambda r: r["is_customer"] and r["active"])[0], customers],
            "sales orders": moved(False),
        },
        "reentered-orders": {"sales orders": added(sale)},
        "part-consignments": {"sales orders": [added(shipment)[0], len(sales)]},
        "delivery-dates": {
            "shipments": edited(shipment, dates_lost),
            "orders with a note of the date": [
                added("common_note", lambda row: row["title"] == "Carrier confirmation")[0],
                len(sales),
            ],
        },
        "purchase-packs": {
            "supplier parts": edited(
                "part_supplierpart", lambda a, b: a["pack_quantity"] != b["pack_quantity"]
            ),
            "purchase order lines": edited(
                purchase_line, lambda a, b: a["quantity"] > b["quantity"]
            ),
        },
        "closed-short": {"sales order lines": short(line), "purchase lines": short(purchase_line)},
        "shared-skus": {"supplier parts": added("part_supplierpart")},
        "depot-rooms": {
            "stock items": edited(
                "stock_stockitem", lambda a, b: a["location_id"] != b["location_id"]
            )
        },
        "quarantine": {
            "stock items": edited("stock_stockitem", lambda a, b: a["status"] != b["status"])
        },
    }


def record() -> dict[str, Any]:
    before, after = expected(Records.ORIGINAL), fingerprints(MODIFIED)
    if before.keys() != after.keys():
        raise RuntimeError("the recipe must not add or remove a table")
    changed = {name: after[name] for name in sorted(after) if after[name] != before[name]}
    old = {name: read(ORIGINAL, name) for name in changed}
    new = {name: read(MODIFIED, name) for name in changed}
    return {
        "recipe_version": 1,
        "recipe_sha256": hashlib.sha256(RECIPE.read_bytes()).hexdigest(),
        "seed": "rest-gauntlet-part-2",
        "reference_instant": "2026-11-30T09:00:00+00:00",
        "changed_tables": changed,
        "rows": {
            name: {
                "before": len(old[name]),
                "added": len(new[name].keys() - old[name].keys()),
                "changed": sum(
                    new[name][pk] != row for pk, row in old[name].items() if pk in new[name]
                ),
                "removed": len(old[name].keys() - new[name].keys()),
            }
            for name in changed
        },
        "coverage": coverage(old, new),
    }


if __name__ == "__main__":
    lock = record()
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(lock, indent=2))
