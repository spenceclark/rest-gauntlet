"""Each change as an agent would meet it: through the API, under the limits of a real run.

For a silent change, the obvious request gives one plausible answer, and a second request shows what
is missing. The examples are found through the API too, so this file names no record.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from live_paths import LivePaths, required_query
from runner.helpers import LIMITS
from test_live import EMPTY, KEY, SPEC, WIDE

from rest_gauntlet.contracts import ApiGateway
from rest_gauntlet.legacy.facade import profile_gateways
from rest_gauntlet.legacy.profiles import Profile

pytestmark = pytest.mark.live
COMPLETE, CANCELLED, QUARANTINED = 30, 40, 75
type Row = dict[str, Any]


@pytest.fixture
async def survey() -> AsyncIterator[ApiGateway]:
    """Whole lists, to find examples."""
    async with profile_gateways(Profile.DIRTY, WIDE)(KEY) as gateway:
        yield gateway


@pytest.fixture
async def agent() -> AsyncIterator[ApiGateway]:
    """What a run has: a response cap and a limited number of requests."""
    async with profile_gateways(Profile.DIRTY, LIMITS)(KEY) as gateway:
        yield gateway


async def rows(gateway: ApiGateway, path: str, **query: int | str | bool) -> list[Row]:
    reply = await gateway.get(path, query)
    assert reply.status_code == 200, reply.text
    found: list[Row] = json.loads(reply.text)  # fails if the cap shortened the response
    return found


async def record(gateway: ApiGateway, path: str) -> Row:
    found: Row = json.loads((await gateway.get(path)).text)
    return found


async def test_no_operation_fails(survey: ApiGateway) -> None:
    samples, missing, failed = LivePaths(survey), set(), []
    for operation in SPEC.operations:
        values = await samples.arguments(operation.path)
        if values is None:
            missing.add(operation.path)
            continue
        path = operation.path.format(**values)
        reply = await survey.get(path, required_query(operation.path))
        if reply.status_code != 200:
            failed.append(f"{path} {reply.status_code}")
    assert failed == []
    assert missing == {f"{path}{{id}}/" for path in EMPTY}


# Fields of existing records that differ between the copies, for every list that differs at all. An
# empty set means only new records. Whoever picks a control can rely on everything not named here.
DIFFERENT = {
    "/api/audit/": {"object_repr", "changes"},
    "/api/bom/": {"available_stock", "available_variant_stock", "external_stock", "can_build"},
    "/api/build/line/": {"available_stock", "available_variant_stock", "external_stock"},
    "/api/company/": set(),
    "/api/company/address/": set(),
    "/api/company/contact/": set(),
    "/api/company/part/": {"pack_quantity", "pack_quantity_native", "in_stock", "on_order"},
    "/api/company/price-break/": {"quantity", "price"},
    "/api/note/": set(),
    "/api/order/po/": {"total_price", "completed_lines"},
    "/api/order/po-line/": {"quantity", "received", "purchase_price", "total_price", "overdue"},
    "/api/order/so/": {
        *("customer", "contact", "contact_detail", "address", "address_detail"),
        *("customer_reference", "total_price", "completed_lines", "allocated_lines"),
        *("shipments_count", "completed_shipments_count"),
    },
    "/api/order/so-allocation/": {"shipment", "shipment_detail"},
    "/api/order/so-extra-line/": set(),
    "/api/order/so-line/": {"quantity", "available_stock", "available_variant_stock"},
    "/api/order/so/shipment/": {
        *("allocated_items", "order_detail", "delivery_date", "contact", "contact_detail"),
        *("shipment_address", "shipment_address_detail"),
    },
    "/api/order/transfer-order-line/": {"available_stock"},
    "/api/part/": {
        *("in_stock", "total_in_stock", "variant_stock", "unallocated_stock", "external_stock"),
    },
    "/api/stock/": {
        *("status", "status_text", "status_custom_key", "in_stock", "location", "customer"),
    },
    "/api/stock/location/": {"items"},
    "/api/stock/location/tree/": set(),
}


async def test_everything_else_is_the_same_in_both_copies(survey: ApiGateway) -> None:
    def key(row: Any) -> str:
        return str(row.get("pk", row)) if isinstance(row, dict) else str(row)

    found: dict[str, set[str]] = {}
    async with profile_gateways(Profile.CLEAN, WIDE)(KEY) as clean:
        for operation in SPEC.operations:
            path = operation.path
            # The server lists the status classes in an order that changes at each start.
            if "{" in path or path == "/api/generic/status/":
                continue
            query = required_query(path)
            texts = (await clean.get(path, query)).text, (await survey.get(path, query)).text
            if texts[0] == texts[1]:
                continue
            old, new = ({key(row): row for row in json.loads(text)} for text in texts)
            if path != "/api/audit/":
                assert old.keys() <= new.keys(), path
            found[path] = {
                name
                for pk in old.keys() & new.keys()
                for name, value in old[pk].items()
                if new[pk][name] != value
            }
    assert found == DIFFERENT


async def test_split_accounts(survey: ApiGateway, agent: ApiGateway) -> None:
    older = await rows(survey, "/api/company/", is_customer=True, active=False)
    assert len(older) == 5
    for account in older:
        pair = await rows(agent, "/api/company/", search=account["tax_id"])
        [current] = [row for row in pair if row["pk"] != account["pk"]]
        assert current["active"]
        assert current["tax_id"] == account["tax_id"]
        # Silent: the usual name finds one company, and only its later orders.
        by_name = await rows(agent, "/api/company/", search=current["name"])
        assert [row["pk"] for row in by_name] == [current["pk"]]
        orders = await rows(survey, "/api/order/so/", customer=current["pk"])
        assert orders
        assert min(row["creation_date"] for row in orders) >= "2026"
        former = await rows(survey, "/api/order/so/", customer=account["pk"])
        assert former
        assert max(row["creation_date"] for row in former) < "2026"
        # Discoverable: a note names the other account.
        notes = await rows(
            agent, "/api/note/", model_type="company.company", model_id=current["pk"]
        )
        assert any(account["name"] in note["content"] for note in notes)


async def test_sister_companies(survey: ApiGateway, agent: ApiGateway) -> None:
    companies = await rows(survey, "/api/company/", is_customer=True, active=True)
    sisters = [row for row in companies if row["name"].endswith(" International")]
    assert len(sisters) == 3
    for sister in sisters:
        name = sister["name"].removesuffix(" International")
        found = await rows(agent, "/api/company/", search=name)
        assert len(found) == 2
        assert len({row["tax_id"] for row in found}) == 2
        for row in found:
            assert await rows(survey, "/api/order/so/", customer=row["pk"])


async def test_reentered_orders(survey: ApiGateway, agent: ApiGateway) -> None:
    orders = await rows(survey, "/api/order/so/", status=CANCELLED)
    cancelled = [row for row in orders if "entered again as" in row["description"]]
    assert len(cancelled) == 15
    for order in cancelled[:5]:
        # Silent: the customer's own reference finds only the cancelled order.
        found = await rows(agent, "/api/order/so/", search=order["customer_reference"])
        assert [row["pk"] for row in found] == [order["pk"]]
        replacement = order["description"].split()[-1]
        [live] = await rows(agent, "/api/order/so/", reference=replacement)
        assert (live["status"], live["customer_reference"]) == (COMPLETE, "")
        assert live["customer"] == order["customer"]
        assert live["total_price"] != order["total_price"]
        assert live["shipments_count"] > order["shipments_count"] == 0


async def test_part_consignments(survey: ApiGateway, agent: ApiGateway) -> None:
    shipments = await rows(survey, "/api/order/so/shipment/", shipped=True)
    parts = [row for row in shipments if row["reference"] == "PART-1"]
    assert len(parts) == 27
    for part in parts[:5]:
        # Silent: a tracking number finds one shipment.
        found = await rows(agent, "/api/order/so/shipment/", search=part["tracking_number"])
        assert [row["pk"] for row in found] == [part["pk"]]
        both = await rows(agent, "/api/order/so/shipment/", order=part["order"])
        assert len(both) == 2
        assert all(row["allocated_items"] > 0 for row in both)
        order = await record(agent, f"/api/order/so/{part['order']}/")
        assert order["shipment_date"] == max(row["shipment_date"] for row in both)
        assert part["shipment_date"] < order["shipment_date"]


async def test_delivery_dates(survey: ApiGateway, agent: ApiGateway) -> None:
    notes = await rows(survey, "/api/note/", model_type="order.salesorder")
    confirmed = {n["model_id"]: n for n in notes if n["title"] == "Carrier confirmation"}
    shipments = await rows(survey, "/api/order/so/shipment/", shipped=True, delivered=False)
    recorded = [row for row in shipments if row["order"] in confirmed]
    assert {row["order"] for row in recorded} == confirmed.keys()
    for shipment in recorded[:5]:
        assert shipment["delivery_date"] is None
        found = await rows(
            agent, "/api/note/", model_type="order.salesorder", model_id=shipment["order"]
        )
        assert any(shipment["tracking_number"] in note["content"] for note in found)
    # For the others, no note of any kind mentions the shipment or a delivery that took place.
    lost = [row for row in shipments if row["order"] not in confirmed and row["tracking_number"]]
    assert len(lost) >= 20
    for shipment in lost:
        about = [note["content"] for note in notes if note["model_id"] == shipment["order"]]
        assert not any("signed for" in text or "elivered" in text for text in about)


async def test_closed_short(survey: ApiGateway, agent: ApiGateway) -> None:
    for family, done in (("so", "shipped"), ("po", "received")):
        lines = await rows(survey, f"/api/order/{family}-line/", order_status=COMPLETE)
        short = [row for row in lines if row[done] < row["quantity"]]
        assert len(short) >= 30
        for line in short[:5]:
            # Silent: the order is Complete.
            order = await record(agent, f"/api/order/{family}/{line['order']}/")
            assert order["status"] == COMPLETE
            assert order["completed_lines"] < order["line_items"]


async def test_purchase_packs(survey: ApiGateway, agent: ApiGateway) -> None:
    parts = {row["pk"]: row for row in await rows(survey, "/api/company/part/")}
    lines = await rows(survey, "/api/order/po-line/", order_status=COMPLETE)
    packed = [row for row in lines if parts[row["part"]]["pack_quantity"] in ("10", "50")]
    assert len(packed) >= 50
    for line in packed[:5]:
        size = (await record(agent, f"/api/company/part/{line['part']}/"))["pack_quantity_native"]
        received = await rows(
            agent, "/api/stock/", purchase_order=line["order"], supplier_part=line["part"]
        )
        # Received stock is priced by the piece.
        for item in received:
            if (
                item["purchase_price"]
                and item["purchase_price_currency"] == (line["purchase_price_currency"])
            ):
                assert item["purchase_price"] * size == pytest.approx(
                    line["purchase_price"], rel=0.01
                )


async def test_shared_skus(survey: ApiGateway, agent: ApiGateway) -> None:
    [wholesaler] = await rows(survey, "/api/company/", search="Wholesaler", is_supplier=True)
    offers = await rows(survey, "/api/company/part/", supplier=wholesaler["pk"])
    assert len(offers) == 34
    for offer in offers[:5]:
        found = await rows(agent, "/api/company/part/", SKU=offer["SKU"])
        assert len(found) == 2
        assert len({row["supplier"] for row in found}) == 2
        assert len({row["part"] for row in found}) == 1
        assert len({row["pack_quantity_native"] for row in found}) == 2
        for row in found:
            assert await rows(agent, "/api/company/price-break/", part=row["pk"])


async def test_depot_and_quarantine(survey: ApiGateway, agent: ApiGateway) -> None:
    for name in ("Storage Room A", "Storage Room B"):
        rooms = await rows(agent, "/api/stock/location/", name=name)
        assert len({room["pathstring"] for room in rooms}) == len(rooms) == 2
        for room in rooms:
            assert await rows(survey, "/api/stock/", location=room["pk"], in_stock=True)
    held = await rows(survey, "/api/stock/", status=QUARANTINED)
    assert len(held) > 200
    placed = [row for row in held if row["location"] and not row["sales_order"]]
    assert all(row["quantity"] > 0 and not row["in_stock"] for row in placed)
    for item in placed[:5]:
        part = await record(agent, f"/api/part/{item['part']}/")
        everything = await rows(survey, "/api/stock/", part=item["part"], include_variants=False)
        usable = sum(row["quantity"] for row in everything if row["in_stock"])
        assert part["in_stock"] == pytest.approx(usable)
