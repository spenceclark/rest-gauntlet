"""Gate G1, against the running fixture: uv run pytest -m live

Start the fixture first with `uv run python fixture/fixture.py reset`. No model is called. Reads
only, apart from the schema export, which runs a second process inside the server's container.
See docs/integration.md for what the known differences mean.
"""

import json
import os
import re
import subprocess
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from live_paths import LivePaths, required_query
from pydantic import SecretStr
from runner.helpers import LIMITS
from scripted_agent import ScriptedAgent, answered, run_schedule

from rest_gauntlet.contracts import (
    STATUS_CLASSES,
    ApiGateway,
    CaseKey,
    GatewayFactory,
    Limits,
    RunKey,
    RunOutcome,
    StrategyId,
)
from rest_gauntlet.evaluation.__main__ import main
from rest_gauntlet.evaluation.cases import load_cases
from rest_gauntlet.evaluation.grading import Grade, Verdict, normalise
from rest_gauntlet.evaluation.keys import load_keys
from rest_gauntlet.gateway import http_gateway_factory
from rest_gauntlet.spec import load_reduced_spec, reduce_document

pytestmark = pytest.mark.live

DATA = Path(__file__).parent / "data"
CASES_PATH, KEYS_PATH = DATA / "smoke-cases.yaml", DATA / "smoke-keys.yaml"
CASES, KEYS = load_cases(CASES_PATH), load_keys(KEYS_PATH)
SPEC = load_reduced_spec()
ORIGIN = "http://127.0.0.1:8608"
HOME = Path(
    os.environ.get("REST_GAUNTLET_FIXTURE_HOME", Path.home() / ".rest-gauntlet" / "fixture")
)
KEY = RunKey(case_id="live", strategy=StrategyId.A, model="none", attempt=1)
# Room for one request to every operation, with whole responses.
WIDE = LIMITS.model_copy(
    update={"target_requests": 500, "target_seconds": 120, "response_chars": 10_000_000}
)

# Where responses break the reduced spec, besides decimals arriving as JSON numbers.
LOCATION = {"location: None is not of type 'integer'"}
VARIANTS = {": 'available_variant_stock' is a required property"}
FEATURES = {": 'features' is a required property"}
ENDPOINTS = {
    f"{field}: '{name}' is a required property"
    for field in ("take_from_detail", "destination_detail")
    for name in ("items", "sublocations")
}
# The fixture has no records of these kinds, so their detail endpoints cannot be tested.
EMPTY = {
    "/api/attachment/",
    "/api/barcode/history/",
    "/api/data-output/",
    "/api/importer/column-mapping/",
    "/api/importer/row/",
    "/api/importer/session/",
    "/api/notifications/",
    "/api/report/asset/",
    "/api/report/snippet/",
}
KNOWN_MISMATCHES = {
    "/api/contenttype/": FEATURES,
    "/api/contenttype/{id}/": FEATURES,
    "/api/part/": {"IPN: None is not of type 'string'"},
    "/api/build/item/": LOCATION,
    "/api/flags/": {f"state: {state} is not of type 'string'" for state in (False, True)},
    "/api/flags/{key}/": {"state: False is not of type 'string'"},
    "/api/order/so-allocation/": LOCATION,
    "/api/order/so-allocation/{id}/": LOCATION,
    "/api/order/transfer-order/": ENDPOINTS,
    "/api/order/transfer-order/{id}/": ENDPOINTS,
    "/api/order/transfer-order-line/": VARIANTS,
    "/api/order/transfer-order-line/{id}/": VARIANTS,
    "/api/stock/{id}/serial-numbers/": {
        "next: None is not of type 'object'",
        "previous: None is not of type 'object'",
    },
}


def secret(file: str, name: str) -> str:
    value = json.loads((HOME / file).read_bytes())[name]
    assert isinstance(value, str)
    return value


def gateways(limits: Limits = LIMITS) -> GatewayFactory:
    token = SecretStr(secret("api.json", "api_token"))
    return http_gateway_factory(origin=ORIGIN, token=token, limits=limits)


@pytest.fixture
async def gateway() -> AsyncIterator[ApiGateway]:
    async with gateways(WIDE)(KEY) as opened:
        yield opened


def differences(ours: Any, live: Any, path: str = "") -> Iterator[str]:
    if isinstance(ours, dict) and isinstance(live, dict):
        for key in ours.keys() | live.keys():
            if key in ours and key in live:
                yield from differences(ours[key], live[key], f"{path}/{key}")
            else:
                yield f"{path}/{key}"
    elif isinstance(ours, list) and isinstance(live, list) and len(ours) == len(live):
        for i, (one, two) in enumerate(zip(ours, live, strict=True)):
            yield from differences(one, two, f"{path}/{i}")
    elif ours != live:
        yield path


def test_the_build_exports_the_reduced_spec() -> None:
    # The web endpoint cannot be compared. InvenTree leaves optional fields out of it.
    # The command puts the server in maintenance for a moment, so other requests can get a 503.
    command = "cd /home/inventree/src/backend/InvenTree && python manage.py schema 2>/dev/null"
    settings = {
        "INVENTREE_SITE_URL": "http://localhost:8000",
        "INVENTREE_CURRENCY_CODES": "AUD,CAD,CNY,EUR,GBP,JPY,NZD,USD",
    }
    options = [part for name, value in settings.items() for part in ("-e", f"{name}={value}")]
    done = subprocess.run(
        ["docker", "exec", *options, "rest-gauntlet-fixture-server-1", "sh", "-c", command],
        capture_output=True,
        check=True,
    )
    text = done.stdout.decode()
    # The command prints other lines around the document.
    text = text[text.index("openapi:") : text.rindex("\ndone")]
    live = reduce_document(yaml.load(text, Loader=yaml.CSafeLoader))
    assert live["info"]["version"] == "608"
    assert live["paths"] == SPEC.document["paths"]
    explained = re.compile(
        # The published schema was exported from SQLite, which has other integer bounds.
        r".*/(maximum|minimum|format)"
        # The dataset adds custom statuses.
        r"|.*/status_custom_key/description"
        # The same list of values under another generated name.
        r"|/components/schemas/(Status2a7Enum|StockItemStatusEnum)"
        r"|/components/schemas/StockItem/properties/status/allOf/0/\$ref"
    )
    found = sorted(differences(SPEC.document, live))
    assert [path for path in found if not explained.fullmatch(path)] == []
    assert len(found) == 42


def json_schema(node: Any) -> Any:
    """OpenAPI 3.0 to JSON Schema, as far as this document needs. Decimals may be numbers."""
    if isinstance(node, list):
        return [json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    # Blank strings match two of the alternatives, so oneOf is too strict here.
    result = {
        "anyOf" if key == "oneOf" else key: json_schema(value)
        for key, value in node.items()
        if key != "nullable"
    }
    if node.get("format") == "decimal":
        result = {"type": ["string", "number"]}
    return {"anyOf": [result, {"type": "null"}]} if node.get("nullable") is True else result


async def test_every_operation_answers_as_the_spec_says(gateway: ApiGateway) -> None:
    components = json_schema(SPEC.document["components"])
    samples = LivePaths(gateway)
    mismatches: dict[str, set[str]] = {}
    empty, missing = set(), set()
    for operation in SPEC.operations:
        item = SPEC.document["paths"][operation.path]["get"]
        query = required_query(operation.path)
        if any(p["name"] == "limit" for p in item.get("parameters", [])):
            query["limit"] = 100
        values = await samples.arguments(operation.path)
        if values is None:
            missing.add(operation.path)
            continue
        path = operation.path.format(**values)
        response = await gateway.get(path, query)
        assert (path, response.status_code) == (path, 200)
        body = json.loads(response.text)
        if body in ([], {}) or (isinstance(body, dict) and body.get("results") == []):
            empty.add(operation.path)
        (content,) = item["responses"]["200"]["content"].values()
        schema = {**json_schema(content["schema"]), "components": components}
        found = {
            f"{field(leaf)}: {leaf.message}"
            for error in Draft202012Validator(schema).iter_errors(body)
            for leaf in leaves(error)
        }
        if found:
            mismatches[operation.path] = found
    assert empty == EMPTY
    assert missing == {f"{path}{{id}}/" for path in EMPTY}
    assert mismatches == KNOWN_MISMATCHES


def field(error: Any) -> str:
    return "/".join(p for p in error.absolute_path if isinstance(p, str) and p != "results")


def leaves(error: Any) -> Iterator[Any]:
    inner = [
        e for e in error.context if not (e.validator == "type" and e.validator_value == "null")
    ]
    if not inner:
        yield error
    for item in inner:
        yield from leaves(item)


async def test_the_status_classes_are_the_ones_the_server_has(gateway: ApiGateway) -> None:
    listed = json.loads((await gateway.get("/api/generic/status/")).text)
    assert sorted(listed) == sorted(STATUS_CLASSES)


async def test_limit_is_optional_and_changes_the_shape(gateway: ApiGateway) -> None:
    path = "/api/order/po/"
    assert isinstance(json.loads((await gateway.get(path)).text), list)
    page = json.loads((await gateway.get(path, {"limit": 1})).text)
    assert set(page) == {"count", "next", "previous", "results"}


def query_database(sql: str) -> Any:
    """As the read-only SQL user. The password goes through the environment, not the arguments."""
    command = "docker exec -e PGPASSWORD rest-gauntlet-fixture-db-1 psql -X -A -t"
    options = ["-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1", "-U", "gauntlet_sql", "-d", "inventree"]
    done = subprocess.run(
        [*command.split(), *options, "-c", sql],
        capture_output=True,
        check=True,
        env={**os.environ, "PGPASSWORD": secret("database.json", "sql_password")},
    )
    return json.loads(done.stdout)


def comparable(value: Any) -> Any:
    """Ignores trailing zeros, which SQL keeps and the key leaves out."""
    if isinstance(value, dict):
        return {key: comparable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [comparable(item) for item in value]
    return re.sub(r"\.?0+$", "", value) if isinstance(value, str) and "." in value else value


@pytest.mark.parametrize("key", KEYS, ids=lambda key: key.case_id)
def test_smoke_answers_match_the_database(key: CaseKey) -> None:
    assert key.sql
    value = query_database(key.sql)
    if key.expected.status == "answered":
        (case,) = [case for case in CASES if case.id == key.case_id]
        expected = normalise(key.expected, case.answer_format)
        assert comparable(value) == comparable(expected)
    else:
        assert value > 1


def ambiguous(bodies: list[Any]) -> Any:
    named = [row for row in bodies[0]["results"] if row["name"] == "Red Widget"]
    if len(named) == 1:
        return answered(named[0]["IPN"])
    return {"status": "needs_clarification", "reason": "ambiguous_identifier"}


async def test_scripted_runs_from_fixture_to_grades(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    agent = ScriptedAgent(
        CASES,
        KEYS,
        {
            "smoke-ipn": lambda b: answered(b[0]["IPN"]),
            "smoke-order-count": lambda b: answered(b[0]["count"]),
            "smoke-line-price": lambda b: answered(
                {
                    "amount": str(b[0]["purchase_price"]),
                    "currency": b[0]["purchase_price_currency"],
                }
            ),
            "smoke-stock-items": lambda b: answered(
                [
                    {"stock_item_id": row["pk"], "quantity": str(row["quantity"])}
                    for row in b[0]["results"]
                ]
            ),
            "smoke-ambiguous": ambiguous,
        },
    )
    runs = tmp_path / "runs"
    agent.down = {"smoke-ipn"}
    agent.slips = {"smoke-order-count": json.dumps(answered(20))}
    await run_schedule(runs, agent, CASES, gateways=gateways(), spec=SPEC, attempts=2)
    agent.down = set()
    _, records = await run_schedule(
        runs, agent, CASES, gateways=gateways(), spec=SPEC, attempts=2, replace_outages=True
    )
    assert [r.error for r in records if r.outcome is not RunOutcome.COMPLETED and not r.usage] == []
    assert len(records) == 12
    for record in records:
        if record.outcome is RunOutcome.COMPLETED:
            assert {event.status_code for event in record.gateway_events} == {200}

    out = tmp_path / "grades.jsonl"
    command = ["grade", str(runs / "records.jsonl"), "--out", str(out)]
    command += ["--cases", str(CASES_PATH), "--keys", str(KEYS_PATH)]
    assert main(command) == 0
    assert "2  replaced outages, not scored" in capsys.readouterr().out
    assert main([*command, "--verify"]) == 0
    grades = [Grade.model_validate_json(line) for line in out.read_text("utf-8").splitlines()]
    current = [grade for grade in grades if grade.superseded_by is None]
    assert len(current) == 10
    failed = [(g.key.case_id, g.verdict) for g in current if not g.passed]
    assert failed == [("smoke-order-count", Verdict.WRONG_ANSWER)]
    stored = "".join(path.read_text("utf-8") for path in runs.glob("*.json*"))
    assert secret("api.json", "api_token") not in stored
