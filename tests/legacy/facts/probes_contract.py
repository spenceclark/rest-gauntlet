"""What the three teams did to the API, one probe for each fact."""

import re
from collections import Counter

from rest_gauntlet.legacy.facts import load_facts

from .survey import PAGE, Api, day_first, number, one, probe, rows


@probe
def company_ids(api: Api) -> None:
    customers = {c["pk"] for c in api.all("company_list")}
    for operation, field, sql in (
        ("account_order_list", "accountRef", "select id, customer_id as c from order_salesorder"),
        ("account_return_list", "accountRef", "select id, customer_id as c from order_returnorder"),
        ("stock_list", "consignee", "select id, customer_id as c from stock_stockitem"),
        ("order_po_list", "supplier", "select id, supplier_id as c from order_purchaseorder"),
        ("company_part_list", "supplier", "select id, supplier_id as c from part_supplierpart"),
        ("company_contact_list", "company", "select id, company_id as c from company_contact"),
        ("company_address_list", "company", "select id, company_id as c from company_address"),
    ):
        stored = {r["id"]: r["c"] for r in rows(sql)}
        text = operation == "stock_list"
        found = {
            number(r["rec_id"]) if text else r["pk"]: number(r[field]) if text else r[field]
            for r in api.all(operation)
        }
        assert found == stored, operation
        used = Counter(company for company in stored.values() if company)
        assert used.keys() <= customers
        company, count = used.most_common(1)[0]
        assert 0 < count < len(stored)
        assert api.count(operation, **{field: company}) == count, operation


@probe
def ids_as_text(api: Api) -> None:
    for operation, table, columns in (
        (
            "stock_list",
            "stock_stockitem",
            {
                "part": "part_id",
                "bin": "location_id",
                "supplier_part": "supplier_part_id",
                "consignee": "customer_id",
                "purchase_order": "purchase_order_id",
                "sales_order": "sales_order_id",
            },
        ),
        ("bin_list", "stock_stocklocation", {"parent": "parent_id"}),
        (
            "xfer_list",
            "order_transferorder",
            {"from_bin": "take_from_id", "to_bin": "destination_id"},
        ),
        ("stock_test_list", "stock_stockitemtestresult", {"stock_item": "stock_item_id"}),
    ):  # fmt: skip
        stored = {
            r["id"]: r for r in rows(f"select id, {', '.join(columns.values())} from {table}")
        }
        found = api.all(operation)
        assert {number(r["rec_id"]) for r in found} == stored.keys()
        for record in found:
            want = stored[int(record["rec_id"])]
            for field, column in columns.items():
                assert number(record[field]) == want[column], (operation, field)
    items = {item["rec_id"] for item in api.all("stock_list")}
    for operation, field in (
        ("account_movement_list", "stockItem"),
        ("wo_issue_list", "stock_item"),
    ):
        for record in api.all(operation):
            assert isinstance(record["pk"], int)
            assert isinstance(record[field], int)
            assert str(record[field]) in items


SALES_DATES = {
    "account_order_list": (
        "order_salesorder",
        {
            "enteredDate": "creation_date",
            "releasedDate": "issue_date",
            "startDate": "start_date",
            "promisedDate": "target_date",
            "despatchDate": "shipment_date",
        },
    ),
    "account_order_line_list": ("order_salesorderlineitem", {"promisedDate": "target_date"}),
    "despatch_list": (
        "order_salesordershipment",
        {"despatchDate": "shipment_date", "podDate": "delivery_date"},
    ),
    "account_return_list": (
        "order_returnorder",
        {
            "enteredDate": "creation_date",
            "releasedDate": "issue_date",
            "startDate": "start_date",
            "promisedDate": "target_date",
            "completeDate": "complete_date",
        },
    ),
    "account_return_line_list": (
        "order_returnorderlineitem",
        {"promisedDate": "target_date", "bookedInDate": "received_date"},
    ),
}
ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


@probe
def day_first_dates(api: Api) -> None:
    ambiguous = 0
    for operation, (table, columns) in SALES_DATES.items():
        chosen = ", ".join(f"{column}::text" for column in columns.values())
        stored = {r["id"]: r for r in rows(f"select id, {chosen} from {table}")}
        for record in api.all(operation):
            for field, column in columns.items():
                date = stored[record["pk"]][column]
                assert record[field] == day_first(date), (operation, field)
                ambiguous += bool(date and int(date[8:]) <= 12 and date[8:] != date[5:7])
    assert ambiguous
    # Each filter reads the day first, on a date that would count otherwise with the month first.
    for operation in ("account_order_list", "account_return_list"):
        table, _ = SALES_DATES[operation]
        telling = 0
        for prefix, column in (
            ("entered", "creation_date"),
            ("promised", "target_date"),
            ("startDate", "start_date"),
            ("completed", "shipment_date" if table == "order_salesorder" else "complete_date"),
        ):
            for day in rows(
                f"select distinct {column}::text as day from {table}"
                f" where extract(day from {column}) <= 12"
                f" and extract(day from {column}) <> extract(month from {column})"
                " order by 1 desc limit 3"
            ):
                year, month, first = day["day"].split("-")
                for suffix, sign in (("Before", "<"), ("After", ">")):
                    right, swapped = (
                        one(f"select count(*) from {table} where {column} {sign} '{date}'")
                        for date in (day["day"], f"{year}-{first}-{month}")
                    )
                    sent = {f"{prefix}{suffix}": day_first(day["day"])}
                    assert api.count(operation, **sent) == right, sent
                    telling += right != swapped
            for suffix in ("Before", "After"):
                assert api.status(operation, **{f"{prefix}{suffix}": "2026-04-03"}) == 400
        assert telling
    # Everywhere else the year comes first.
    for operation, table, field, column in (
        ("order_po_list", "order_purchaseorder", "creation_date", "creation_date"),
        ("order_po_list", "order_purchaseorder", "complete_date", "complete_date"),
        ("xfer_list", "order_transferorder", "creation_date", "creation_date"),
        ("stock_list", "stock_stockitem", "counted", "stocktake_date"),
        ("wo_mstr_list", "build_build", "due", "target_date"),
        ("pt_mstr_list", "part_part", "entered", "creation_date"),
    ):
        dates = {r["id"]: r["d"] for r in rows(f"select id, {column}::text as d from {table}")}
        records = api.all(operation)
        assert any(record[field] for record in records), (operation, field)
        for record in records:
            assert record[field] == dates[int(record.get("pk") or record["rec_id"])]
    stamps = [order["updatedAt"] for order in api.all("account_order_list") if order["updatedAt"]]
    assert stamps
    assert all(ISO.match(stamp) for stamp in stamps)


@probe
def codes_without_labels(api: Api) -> None:
    states = {
        r["key"]: r
        for r in rows(
            "select key, label, logical_key from common_inventreecustomuserstatemodel"
            " where reference_status = 'StockStatus'"
        )
    }
    generic = api.get("generic_status_retrieve", statusmodel="TransferOrderStatus")
    for operation, table, field, listed in (
        ("stock_list", "stock_stockitem", "cond", api.get("stock_cond_codes")),
        ("xfer_list", "order_transferorder", "state", generic),
    ):
        labels = {v["key"]: v["label"] for v in listed["values"].values()}
        stored = {
            r["id"]: (r["status"], r["custom"])
            for r in rows(f"select id, status, status_custom_key as custom from {table}")
        }
        for record in api.all(operation):
            assert not any("text" in name or "label" in name for name in record if "stat" in name)
            codes = record[field], record[f"{field}_ext"]
            status, exact = stored[int(record["rec_id"])]
            # Stock repeats the built-in code where there is no custom one. Transfers give null.
            assert codes == (status, exact or (status if field == "cond" else None))
            assert {code for code in codes if code is not None} <= labels.keys()
        if operation == "stock_list":
            custom = [r for r in api.all(operation) if r["cond_ext"] in states]
            assert custom
            for record in custom:
                state = states[record["cond_ext"]]
                assert record["cond"] == state["logical_key"] != state["key"]
                assert labels[state["key"]] == state["label"]
    assert not [o for o in api.paths if o.startswith("xfer") and "status" in o]


@probe
def numbered_pages(api: Api) -> None:
    (fact,) = [fact for fact in load_facts().facts if fact.id == "numbered-pages"]
    numbered = {operation for operation in api.paths if api.numbered(operation)}
    assert set(fact.affects[0].operations or ()) == numbered
    longer = 0
    for operation in sorted(numbered):
        page = api.get(operation, page_size=100)
        assert set(page) == {"page", "page_size", "total_rows", "results"}
        total = page["total_rows"]
        assert len(page["results"]) == min(total, PAGE), operation
        longer += total > PAGE
        last = max(1, -(-total // PAGE))
        sizes = {last: total - PAGE * (last - 1), last + 1: 0}
        for number_, size in sizes.items():
            found = api.get(operation, page=number_, page_size=100)["results"]
            assert len(found) == size, (operation, number_)
    assert longer
    # `all` reads every page and checks that the rows add up to the total. None comes twice.
    for operation in ("stock_list", "pt_mstr_list", "wo_det_list"):
        keys = [r.get("pk", r.get("rec_id")) for r in api.all(operation)]
        assert len(set(keys)) == len(keys)


@probe
def list_paging(api: Api) -> None:
    (fact,) = [fact for fact in load_facts().facts if fact.id == "list-paging"]
    for operation in fact.affects[0].operations or ():
        page = api.get(operation, limit=1)
        assert set(page) == {"count", "next", "previous", "results"}
        assert len(page["results"]) == 1
        queries: list[dict[str, int]] = [{}]
        if page["count"] < 500:  # Whole lists are slow, so the long ones are fetched once.
            queries += [{"offset": 1}, {"limit": 0}]
        for query in queries:
            found = api.get(operation, **query)
            assert isinstance(found, list), operation
            assert len(found) == page["count"], operation
    unpaged = {
        operation
        for operation in api.paths
        if operation.endswith("_list") and not api.takes(operation, "limit", "page")
    }
    # Named here, so that a new endpoint fails this test instead of being called by it.
    assert unpaged == {"flags_list", "importer_models_list", "order_po__transitions_list"}
    for operation in unpaged:
        order = one("select min(id) from order_purchaseorder")
        path = {"id": order} if "{id}" in api.paths[operation] else {}
        assert isinstance(api.get(operation, **path), list), operation
