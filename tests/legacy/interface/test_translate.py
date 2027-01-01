"""The legacy contract behind the real gateway, over a stub server. Expected values by hand."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from rest_gauntlet.contracts import GatewayResponse, Query, StrategyContext
from rest_gauntlet.legacy.facade import FacadeTrace, profile_gateways
from rest_gauntlet.legacy.interface import LegacyTranslator, load_legacy_spec
from rest_gauntlet.legacy.profiles import Profile
from rest_gauntlet.strategies.generated_tools import GeneratedTools

from ..test_facade import KEY, LIMITS, UPSTREAM

TRANSLATOR = LegacyTranslator()
ORDER = {
    "pk": 7,
    "customer": 30,
    "customer_reference": "007",
    "reference": "SO0001",
    "target_date": "2026-04-03",
    "shipment_date": None,
    "status": 20,
    "status_text": "Shipped",
    "total_price": 1.50,
    "updated_at": "2026-11-26 10:39",
}
ITEM = {
    "pk": 9,
    "part": 82,
    "quantity": 0.0,
    "customer": None,
    "serial": "0010",
    "status": 50,
    "status_custom_key": 150,
    "status_text": "Incoming goods inspection",
    "creation_date": "2026-08-20 11:00",
    "location_detail": {"pk": 3, "name": "Shelf", "pathstring": "Shed/Shelf"},
}
LEGACY_ORDER = {
    "pk": 7,
    "accountRef": 30,
    "accountOrderNo": "007",
    "orderNo": "SO0001",
    "promisedDate": "03/04/2026",
    "despatchDate": None,
    "status": 20,
    "statusText": "Shipped",
    "orderTotal": 1.5,
    "updatedAt": "2026-11-26 10:39",
}
LEGACY_ITEM = {
    "rec_id": "9",
    "part": "82",
    "qty": 0.0,
    "consignee": None,
    "serial": "0010",
    "cond": 50,
    "cond_ext": 150,
    "creation_date": "2026-08-20 11:00",
    "bin_detail": {"rec_id": "3", "name": "Shelf", "full_path": "Shed/Shelf"},
}


class Server:
    def __init__(self, status_code: int = 200, text: str | None = None, **body: Any) -> None:
        self.status_code, self.text = status_code, text or json.dumps(body)
        self.requests: list[httpx2.Request] = []
        self.traces: list[FacadeTrace] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status_code, text=self.text)

    def gateways(self) -> Any:
        return profile_gateways(
            Profile.LEGACY,
            LIMITS,
            trace=self.traces.append,
            upstream=UPSTREAM,
            token=SecretStr("real-token"),
            translator=TRANSLATOR,
            transport=httpx2.MockTransport(self),
        )

    async def get(self, path: str, query: Query | None = None) -> GatewayResponse:
        async with self.gateways()(KEY) as gateway:
            response: GatewayResponse = await gateway.get(path, query)
            return response

    @property
    def query(self) -> dict[str, str]:
        return dict(self.requests[-1].url.params)


def page(*rows: Any, count: int | None = None, next: str | None = None) -> dict[str, Any]:
    total = len(rows) if count is None else count
    return {"count": total, "next": next, "previous": None, "results": list(rows)}


async def test_a_sales_order_list() -> None:
    link = f"{UPSTREAM}/api/order/so/?customer=30&limit=1&offset=1&ordering=-target_date"
    server = Server(**page(ORDER, count=2, next=link))
    response = await server.get(
        "/api/order/so/",
        {"accountRef": 30, "limit": 1, "ordering": "-promisedDate", "promisedAfter": "03/04/2026"},
    )
    assert server.query == {
        "customer": "30",
        "limit": "1",
        "ordering": "-target_date",
        "target_date_after": "2026-04-03",
    }
    body = json.loads(response.text)
    assert body["results"] == [LEGACY_ORDER]
    assert body["count"] == 2
    url = httpx2.URL(body["next"])
    assert dict(url.params) == {
        "accountRef": "30",
        "limit": "1",
        "offset": "1",
        "ordering": "-promisedDate",
        "promisedAfter": "03/04/2026",
    }
    assert str(UPSTREAM) not in response.text
    assert server.traces[0].applied == ("sales.dates", "sales.names")


async def test_a_stock_list_has_pages_text_ids_and_codes() -> None:
    server = Server(**page(ITEM, count=61))
    response = await server.get("/api/stock/", {"bin": "3", "page": 3, "page_size": 20})
    assert server.query == {"location": "3", "limit": "20", "offset": "40"}
    assert json.loads(response.text) == {
        "page": 3,
        "page_size": 20,
        "total_rows": 61,
        "results": [LEGACY_ITEM],
    }


async def test_a_large_page_gives_what_it_says_it_gives() -> None:
    server = Server(**page(ITEM, count=61))
    response = await server.get("/api/stock/", {"page_size": 1000, "page": 2})
    assert server.query == {"limit": "25", "offset": "25"}
    assert json.loads(response.text)["page_size"] == 25
    assert "warehouse.page-limit" in server.traces[0].applied
    await server.get("/api/stock/")
    assert server.query == {"limit": "25", "offset": "0"}


async def test_embedded_records_look_as_they_do_on_their_own() -> None:
    line = {"pk": 1, "item": 9, "received_date": "2026-01-02", "item_detail": ITEM}
    order = ORDER | {"customer_detail": {"pk": 30, "name": "A"}}
    server = Server(text=json.dumps(line | {"order_detail": order}))
    response = await server.get("/api/order/ro-line/1/")
    assert json.loads(response.text) == {
        "pk": 1,
        "stockItem": 9,
        "bookedInDate": "02/01/2026",
        "stockItemDetail": LEGACY_ITEM,
        # Companies belong to purchasing, which changed nothing.
        "orderDetail": {
            # A return order has no shipment date of its own, so the field is not in its schema.
            **{k: v for k, v in LEGACY_ORDER.items() if k != "despatchDate"},
            "shipment_date": None,
            "accountDetail": {"pk": 30, "name": "A"},
        },
    }


@pytest.mark.parametrize("path", ["/api/order/po/", "/api/company/", "/api/project-code/"])
async def test_what_nobody_changed_is_passed_on_as_it_is(path: str) -> None:
    text = '{"results": [{"customer": 1.50, "target_date": "2026-04-03"}],  "count": 1}'
    server = Server(text=text)
    response = await server.get(path, {"limit": 1, "customer": 4, "unknown": "x"})
    assert server.query == {"limit": "1", "customer": "4", "unknown": "x"}
    assert response.text == text
    assert server.traces[0].applied == ()


@pytest.mark.parametrize(
    ("path", "query", "name"),
    [
        # The old name, which the original would take.
        ("/api/order/so/", {"customer": 4}, "customer"),
        ("/api/order/so/", {"enteredAfter": "2026-04-03"}, "enteredAfter"),
        ("/api/order/so/", {"enteredAfter": "31/02/2026"}, "enteredAfter"),
        ("/api/order/so/", {"enteredAfter": "12/25/2026"}, "enteredAfter"),
        ("/api/order/so/", {"ordering": "target_date"}, "ordering"),
        ("/api/order/so/", {"page": 2}, "page"),
        ("/api/order/so/7/", {"nothing": 1}, "nothing"),
        ("/api/stock/", {"limit": 5}, "limit"),
        ("/api/stock/", {"offset": 5}, "offset"),
        ("/api/stock/", {"page": 0}, "page"),
        ("/api/stock/", {"page": "-1"}, "page"),
        ("/api/stock/", {"page_size": "all"}, "page_size"),
        ("/api/part/", {"in_stock": 1}, "in_stock"),
    ],
)
async def test_an_invalid_request_is_a_400_and_goes_no_further(
    path: str, query: Query, name: str
) -> None:
    server = Server(**page())
    response = await server.get(path, query)
    assert response.status_code == 400
    assert list(json.loads(response.text)) == [name]
    assert server.requests == []


async def test_an_upstream_error_names_the_public_parameter() -> None:
    server = Server(status_code=400, customer=["Select a valid choice."])
    response = await server.get("/api/order/so/", {"accountRef": 999999})
    assert json.loads(response.text) == {"accountRef": ["Select a valid choice."]}


@pytest.mark.parametrize(
    ("status_code", "text"), [(502, "<html>"), (500, '{"path":"/api/stock/"}'), (200, "not JSON")]
)
async def test_other_bodies_are_passed_on(status_code: int, text: str) -> None:
    server = Server(status_code=status_code, text=text)
    response = await server.get("/api/stock/")
    assert (response.status_code, response.text) == (status_code, text)
    assert server.traces[0].fault is None


async def test_a_list_without_a_limit_has_no_wrapper() -> None:
    server = Server(text=json.dumps([ORDER]))
    response = await server.get("/api/order/so/")
    assert json.loads(response.text) == [LEGACY_ORDER]


@pytest.fixture
async def tools() -> AsyncIterator[tuple[Server, Any]]:
    server = Server(**page(ITEM, count=61))
    async with (
        server.gateways()(KEY) as gateway,
        GeneratedTools().open(StrategyContext(gateway, load_legacy_spec())) as bundle,
    ):
        (toolset,) = bundle.toolsets
        context = RunContext[None](deps=None, model=TestModel(), usage=RunUsage())
        available = await toolset.get_tools(context)

        async def call(name: str, arguments: dict[str, Any]) -> Any:
            return await toolset.call_tool(name, arguments, context, available[name])

        yield server, call


@pytest.mark.parametrize("bin_", [3, "3"])
async def test_a_generated_tool_takes_an_id_as_a_number_or_as_text(tools: Any, bin_: Any) -> None:
    server, call = tools
    result = await call("stock_list", {"bin": bin_, "page": 2})
    assert server.query == {"location": "3", "limit": "25", "offset": "25"}
    assert result["results"] == [LEGACY_ITEM]


async def test_a_generated_tool_sends_day_first_dates(tools: Any) -> None:
    server, call = tools
    server.text = json.dumps(page(ORDER))
    await call("account_order_list", {"limit": 1, "enteredBefore": "03/04/2026"})
    assert server.query == {"limit": "1", "created_before": "2026-04-03"}


async def test_an_old_name_is_dropped_before_it_is_sent(tools: Any) -> None:
    """FastMCP's default, in all four profiles. See legacy-plan.md."""
    server, call = tools
    server.text = json.dumps(page(ORDER))
    await call("account_order_list", {"limit": 1, "customer": 4})
    assert server.query == {"limit": "1"}
