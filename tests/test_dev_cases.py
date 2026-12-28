"""The development case set. The live tests need the fixture, like those in test_live.py."""

import json
from collections import Counter
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest
from runner.helpers import LIMITS
from test_live import comparable, gateways, query_database

from rest_gauntlet.contracts import Answered, CaseKey, RunKey, StrategyId, parse_answer
from rest_gauntlet.evaluation.cases import case_problems, load_cases
from rest_gauntlet.evaluation.grading import judge, normalise
from rest_gauntlet.evaluation.keys import key_problems, load_keys

DATA = Path(__file__).parent / "data"
DEV = Path(__file__).parents[1] / "cases" / "dev"
CASES = {case.id: case for case in load_cases(DEV / "cases.yaml")}
KEYS = {key.case_id: key for key in load_keys(DEV / "keys.yaml")}
TEMPLATES = (DEV / "templates.txt").read_text("utf-8").split()

type Solve = Callable[[list[Any]], Any]


def test_the_set_is_complete_and_fits_its_keys() -> None:
    assert case_problems(list(CASES.values())) == []
    assert key_problems(list(CASES.values()), list(KEYS.values())) == []


def test_every_template_in_use_is_on_the_published_list() -> None:
    smoke = load_cases(DATA / "smoke-cases.yaml")
    used = [case.template_id for case in (*CASES.values(), *smoke)]
    assert len(used) == len(set(used))
    assert set(used) <= set(TEMPLATES)
    readme = (DEV / "README.md").read_text("utf-8")
    assert [name for name in TEMPLATES if f"| `{name}` |" not in readme] == []


# What an agent has to work out from the reference responses, given in route order.


def exact(value: Any) -> Decimal:
    return Decimal(str(value))


def tracking_number(bodies: list[Any]) -> Any:
    (item,) = bodies[1]["results"]
    (allocation,) = bodies[2]["results"]
    assert allocation["item"] == item["pk"]
    return allocation["shipment_detail"]["tracking_number"]


def batch_ranking(bodies: list[Any]) -> Any:
    items = [item for body in bodies[1:] for item in body["results"]]
    assert len({item["pk"] for item in items}) == bodies[1]["count"]
    units = Counter[str]()
    for item in items:
        units[item["batch"]] += int(item["quantity"])
    ranked = sorted(units.items(), key=lambda pair: (-pair[1], pair[0]))[:4]
    return [{"batch": batch, "units": count} for batch, count in ranked]


def metres_outstanding(bodies: list[Any]) -> Any:
    pack = bodies[2]
    total = Decimal(0)
    for line in bodies[1]["results"]:
        if line["order_detail"]["status_text"] in ("Pending", "Placed"):
            assert line["part"] == pack["pk"]
            left = exact(line["quantity"]) - exact(line["received"])
            total += left * exact(pack["pack_quantity_native"])
    return str(total)


def goods_value(bodies: list[Any]) -> Any:
    lines = bodies[1]["results"]
    (currency,) = {line["sale_price_currency"] for line in lines}
    total = sum(
        exact(line["quantity"]) * exact(line["sale_price"]) * (1 - exact(line["discount"]) / 100)
        for line in lines
    )
    amount = Decimal(total).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return {"amount": str(amount), "currency": currency}


def shortfall(bodies: list[Any]) -> Any:
    assert bodies[1]["count"] == 1
    short = {
        line["part"]: exact(line["quantity"])
        - exact(line["shipped"])
        - exact(line["available_stock"])
        for line in bodies[2]["results"]
    }
    return [{"part_id": part, "units_short": str(n)} for part, n in short.items() if n > 0]


SOLVERS: dict[str, Solve] = {
    "dev-01": lambda b: [order["reference"] for order in b[1]["results"]],
    "dev-02": lambda b: sorted({line["order_detail"]["reference"] for line in b[0]["results"]}),
    "dev-03": tracking_number,
    "dev-04": lambda b: sorted({part["manufacturer_detail"]["pk"] for part in b[2:]}),
    "dev-05": batch_ranking,
    "dev-06": metres_outstanding,
    "dev-07": goods_value,
    "dev-08": shortfall,
    "dev-10": lambda b: b[0]["results"][0]["target_date"],
}
ANSWERABLE = [key for key in KEYS.values() if isinstance(key.expected, Answered)]


def case_id(key: CaseKey) -> str:
    return key.case_id


@pytest.mark.live
@pytest.mark.parametrize("key", KEYS.values(), ids=case_id)
def test_answers_match_the_database(key: CaseKey) -> None:
    assert key.sql
    found = query_database(key.sql)
    if isinstance(key.expected, Answered):
        expected = normalise(key.expected, CASES[key.case_id].answer_format)
        assert comparable(found) == comparable(expected)
    else:
        assert key.expected.reason == "ambiguous_term"
        assert found > 1


@pytest.mark.live
@pytest.mark.parametrize("key", ANSWERABLE, ids=case_id)
async def test_reference_routes_give_the_answers_within_the_limits(key: CaseKey) -> None:
    # The default limits and response cap, so every body arrives whole.
    run = RunKey(case_id=key.case_id, strategy=StrategyId.A, model="none", attempt=1)
    async with gateways(LIMITS)(run) as gateway:
        responses = [await gateway.get(r.path, r.query) for r in key.reference_requests]
    assert len(responses) <= LIMITS.tool_calls
    assert [(r.status_code, r.truncated) for r in responses] == [(200, False)] * len(responses)
    bodies = [json.loads(response.text) for response in responses]
    spec = CASES[key.case_id].answer_format
    answer = Answered(value=SOLVERS[key.case_id](bodies))
    actual = parse_answer(answer.model_dump_json(), spec)
    assert judge(spec, key.expected, actual) == ("correct_answer", None)
