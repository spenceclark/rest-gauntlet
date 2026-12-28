"""The harder development set. The live tests need the fixture, like those in test_dev_cases.py."""

import json
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest
from runner.helpers import LIMITS
from test_dev_cases import CASES as FIRST_CASES
from test_dev_cases import TEMPLATES, Solve, case_id, exact
from test_live import comparable, gateways, query_database

from rest_gauntlet.contracts import Answered, CaseKey, RunKey, StrategyId, parse_answer
from rest_gauntlet.evaluation.cases import case_problems, load_cases
from rest_gauntlet.evaluation.grading import judge, normalise
from rest_gauntlet.evaluation.keys import key_problems, load_keys

HARD = Path(__file__).parents[1] / "cases" / "dev-hard"
CASES = {case.id: case for case in load_cases(HARD / "cases.yaml")}
KEYS = {key.case_id: key for key in load_keys(HARD / "keys.yaml")}
ANSWERABLE = [key for key in KEYS.values() if isinstance(key.expected, Answered)]


def test_the_set_is_complete_and_fits_its_keys() -> None:
    assert case_problems(list(CASES.values())) == []
    assert key_problems(list(CASES.values()), list(KEYS.values())) == []


def test_ids_and_templates_are_new_and_the_templates_are_published() -> None:
    assert not CASES.keys() & FIRST_CASES.keys()
    used = [case.template_id for case in CASES.values()]
    assert len(used) == len(set(used))
    assert not set(used) & {case.template_id for case in FIRST_CASES.values()}
    assert set(used) <= set(TEMPLATES)


def test_the_three_serial_questions_differ_only_in_the_serial() -> None:
    serials = {"hard-04": "1453", "hard-09": "1037", "hard-10": "355"}
    assert len({CASES[name].question.replace(n, "N") for name, n in serials.items()}) == 1


# What an agent has to work out from the reference responses, given in route order.


def rows(bodies: list[Any]) -> list[Any]:
    """The rows of a list read page by page, checked to be complete."""
    found = [row for body in bodies for row in body["results"]]
    assert len({row["pk"] for row in found}) == len(found) == bodies[0]["count"]
    return found


def money(amount: Decimal, lines: list[Any], field: str) -> Any:
    (currency,) = {line[field] for line in lines}
    return {"amount": str(amount.quantize(Decimal("0.01"), ROUND_HALF_UP)), "currency": currency}


def boards_received(bodies: list[Any]) -> Any:
    (part,) = [
        p for p in bodies[0]["results"] if (p["name"], p["revision"]) == ("Widget Board", "A")
    ]
    pack = bodies[2]
    assert pack["part"] == part["pk"]
    lines = rows(bodies[1:2])
    assert {line["part"] for line in lines} == {pack["pk"]}
    return int(sum(exact(line["received"]) for line in lines) * exact(pack["pack_quantity_native"]))


def orders_sharing_batch(bodies: list[Any]) -> Any:
    (faulty,) = bodies[1]["results"]
    items = rows(bodies[2:])
    assert {item["batch"] for item in items} == {faulty["batch"]}
    return sorted({item["sales_order_reference"] for item in items})


def delivery_date(bodies: list[Any]) -> Any:
    (item,) = bodies[0]["results"]
    (allocation,) = bodies[1]["results"]
    assert allocation["item"] == item["pk"]
    return allocation["shipment_detail"]["delivery_date"]


def top_customers(bodies: list[Any]) -> Any:
    units = Counter[int]()
    for item in rows(bodies[1:]):
        units[item["customer"]] += int(item["quantity"])
    ranked = sorted(units.items(), key=lambda pair: (-pair[1], pair[0]))[:3]
    return [{"customer_id": customer, "units": count} for customer, count in ranked]


def cost_per_litre(bodies: list[Any]) -> Any:
    lines = rows(bodies[1:2])
    litres = {pack["pk"]: exact(pack["pack_quantity_native"]) for pack in bodies[2]["results"]}
    cost = sum(
        exact(line["received"])
        * exact(line["purchase_price"])
        * (1 - exact(line["discount"]) / 100)
        for line in lines
    )
    volume = sum(exact(line["received"]) * litres[line["part"]] for line in lines)
    return money(Decimal(cost) / Decimal(volume), lines, "purchase_price_currency")


def value_left_to_ship(bodies: list[Any]) -> Any:
    orders = {order["pk"] for body in bodies[1:3] for order in rows([body])}
    lines = [line for body in bodies[3:] for line in rows([body])]
    assert {line["order"] for line in lines} == orders
    total = sum(
        (exact(line["quantity"]) - exact(line["shipped"]))
        * exact(line["sale_price"])
        * (1 - exact(line["discount"]) / 100)
        for line in lines
    )
    return money(Decimal(total), lines, "sale_price_currency")


def gateways_with_failed_board(bodies: list[Any]) -> Any:
    (template,) = [t["pk"] for t in bodies[1] if t["test_name"] == "LED Check"]
    failures = rows(bodies[2:3])
    assert {failure["template"] for failure in failures} == {template}
    items = {body["pk"]: body for body in bodies[3:]}
    boards = [items[failure["stock_item"]] for failure in failures]
    units = [items[board["belongs_to"]] for board in boards if board["belongs_to"]]
    return sorted(
        {u["serial"] for u in units if u["part_detail"]["name"] == "Edge Gateway Controller"}
    )


SOLVERS: dict[str, Solve] = {
    "hard-01": lambda b: [
        order["reference"]
        for order in rows(b[1:])
        if order["target_date"] and order["complete_date"] > order["target_date"]
    ],
    "hard-02": boards_received,
    "hard-03": orders_sharing_batch,
    "hard-04": delivery_date,
    "hard-05": top_customers,
    "hard-06": cost_per_litre,
    "hard-07": value_left_to_ship,
    "hard-08": gateways_with_failed_board,
}

# Plausible shortcuts. Each has to give something other than the right answer.
YELLOW = """FROM order_purchaseorderlineitem l JOIN part_supplierpart sp ON sp.id = l.part_id
JOIN order_purchaseorder o ON o.id = l.order_id WHERE sp.part_id = 91"""
NORTHWIND = "FROM order_salesorder o WHERE o.customer_id = 163 AND o.status IN (10, 15)"
NORTHWIND_LINES = """FROM order_salesorderlineitem l JOIN order_salesorder o ON o.id = l.order_id
WHERE o.customer_id = 163"""
FAILED_BOARDS = """FROM stock_stockitemtestresult r
JOIN stock_stockitem board ON board.id = r.stock_item_id
LEFT JOIN stock_stockitem unit ON unit.id = board.belongs_to_id
WHERE board.part_id = 11330 AND NOT r.result"""


def as_money(amount: str, currency: str, source: str) -> str:
    return (
        f"SELECT json_build_object('amount', round({amount}, 2)::text, 'currency', '{currency}') "
        + source
    )


SHORTCUTS: dict[tuple[str, str], str] = {
    ("hard-01", "count orders completed on the target date"): """
        SELECT json_agg(reference) FROM order_purchaseorder
        WHERE supplier_id = 1 AND status = 30 AND complete_date >= target_date""",
    ("hard-01", "read the first 12 orders only"): """
        SELECT json_agg(reference) FROM (SELECT * FROM order_purchaseorder
        WHERE supplier_id = 1 AND status = 30 ORDER BY reference DESC LIMIT 12) o
        WHERE complete_date > target_date""",
    ("hard-02", "count packs"): """
        SELECT to_json(sum(l.received)::int) FROM order_purchaseorderlineitem l
        JOIN part_supplierpart sp ON sp.id = l.part_id WHERE sp.part_id = 68""",
    ("hard-02", "add both revisions"): """
        SELECT to_json(sum(l.received * sp.pack_quantity_native)::int)
        FROM order_purchaseorderlineitem l
        JOIN part_supplierpart sp ON sp.id = l.part_id WHERE sp.part_id IN (68, 912)""",
    ("hard-02", "use the stock on hand"): """
        SELECT to_json(sum(quantity)::int) FROM stock_stockitem WHERE part_id = 68""",
    ("hard-03", "ignore the product"): """
        SELECT json_agg(DISTINCT o.reference) FROM stock_stockitem s
        JOIN order_salesorder o ON o.id = s.sales_order_id WHERE s.batch = 'B2608-38'""",
    ("hard-03", "read the first 16 units only"): """
        SELECT json_agg(DISTINCT o.reference) FROM (SELECT * FROM stock_stockitem
        WHERE batch = 'B2608-38' AND part_id = 11309 ORDER BY id LIMIT 16) s
        JOIN order_salesorder o ON o.id = s.sales_order_id""",
    ("hard-04", "use the shipping date"): """
        SELECT to_json(sh.shipment_date) FROM stock_stockitem s
        JOIN order_salesorderallocation a ON a.item_id = s.id
        JOIN order_salesordershipment sh ON sh.id = a.shipment_id WHERE s.serial = '1453'""",
    ("hard-05", "add the XL"): """
        SELECT json_agg(json_build_object('customer_id', customer_id, 'units', n)
        ORDER BY n DESC, customer_id) FROM (SELECT customer_id, count(*)::int n
        FROM stock_stockitem WHERE part_id IN (11297, 11298) AND customer_id IS NOT NULL
        GROUP BY 1 ORDER BY n DESC, 1 LIMIT 3) t""",
    ("hard-06", "treat every pack as a litre"): as_money(
        "sum(l.received * l.purchase_price) / sum(l.received)", "EUR", YELLOW
    ),
    ("hard-06", "use ordered quantities"): as_money(
        "sum(l.quantity * l.purchase_price) / sum(l.quantity * sp.pack_quantity_native)",
        "EUR",
        YELLOW,
    ),
    ("hard-06", "leave out the open order"): as_money(
        "sum(l.received * l.purchase_price) / sum(l.received * sp.pack_quantity_native)",
        "EUR",
        YELLOW + " AND o.status = 30",
    ),
    ("hard-06", "average the line prices without weighting"): as_money(
        "avg(l.purchase_price / sp.pack_quantity_native)", "EUR", YELLOW + " AND l.received > 0"
    ),
    ("hard-07", "add up the order totals"): as_money("sum(o.total_price)", "GBP", NORTHWIND),
    ("hard-07", "include what has shipped"): as_money(
        "sum(l.quantity * l.sale_price)", "GBP", NORTHWIND_LINES + " AND o.status IN (10, 15)"
    ),
    ("hard-07", "include lost and cancelled orders"): as_money(
        "sum((l.quantity - l.shipped) * l.sale_price)", "GBP", NORTHWIND_LINES
    ),
    ("hard-08", "count every failed test"): f"""
        SELECT json_agg(DISTINCT unit.serial) {FAILED_BOARDS} AND unit.part_id = 11333""",
    ("hard-08", "ignore which product the board is in"): f"""
        SELECT json_agg(DISTINCT unit.serial) {FAILED_BOARDS} AND r.template_id = 156
        AND unit.id IS NOT NULL""",
    ("hard-08", "give the boards' own serials"): f"""
        SELECT json_agg(DISTINCT board.serial) {FAILED_BOARDS} AND r.template_id = 156
        AND unit.part_id = 11333""",
}


@pytest.mark.live
@pytest.mark.parametrize("key", KEYS.values(), ids=case_id)
def test_answers_match_the_database(key: CaseKey) -> None:
    assert key.sql
    found = query_database(key.sql)
    if isinstance(key.expected, Answered):
        expected = normalise(key.expected, CASES[key.case_id].answer_format)
        assert comparable(found) == comparable(expected)
    elif key.expected.reason == "ambiguous_identifier":
        assert found > 1
    else:
        assert found == 0


@pytest.mark.live
@pytest.mark.parametrize(("name", "shortcut"), SHORTCUTS, ids=lambda value: value)
def test_shortcuts_give_a_wrong_answer(name: str, shortcut: str) -> None:
    spec = CASES[name].answer_format
    found = Answered(value=query_database(SHORTCUTS[name, shortcut]))
    actual = parse_answer(found.model_dump_json(), spec)
    assert judge(spec, KEYS[name].expected, actual)[0] == "wrong_answer"


async def fetch(key: CaseKey) -> list[Any]:
    """The reference responses, with the default limits and response cap."""
    run = RunKey(case_id=key.case_id, strategy=StrategyId.A, model="none", attempt=1)
    async with gateways(LIMITS)(run) as gateway:
        responses = [await gateway.get(r.path, r.query) for r in key.reference_requests]
    assert len(responses) <= LIMITS.tool_calls
    assert [(r.status_code, r.truncated) for r in responses] == [(200, False)] * len(responses)
    return [json.loads(response.text) for response in responses]


@pytest.mark.live
@pytest.mark.parametrize("key", ANSWERABLE, ids=case_id)
async def test_reference_routes_give_the_answers_within_the_limits(key: CaseKey) -> None:
    spec = CASES[key.case_id].answer_format
    answer = Answered(value=SOLVERS[key.case_id](await fetch(key)))
    actual = parse_answer(answer.model_dump_json(), spec)
    assert judge(spec, key.expected, actual) == ("correct_answer", None)


@pytest.mark.live
async def test_the_api_shows_why_two_serials_cannot_be_answered() -> None:
    (shared,) = await fetch(KEYS["hard-09"])
    units = rows([shared])
    assert len({unit["part"] for unit in units}) == len(units) > 1
    assert all(unit["customer"] for unit in units)
    assert delivery_date(await fetch(KEYS["hard-10"])) is None
