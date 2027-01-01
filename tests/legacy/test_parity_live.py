"""The Clean profile against Part 1's own fixture: uv run pytest -m live tests/legacy

Reads only, and no model is called. Both fixtures must be running.
"""

import json
from typing import Any

import pytest
from live_paths import LivePaths, required_query
from test_live import EMPTY, KEY, SPEC, WIDE
from test_live import gateways as part1_gateways
from test_strategy_e import definitions

from rest_gauntlet.contracts import Query
from rest_gauntlet.legacy.contract import load_contract_spec
from rest_gauntlet.legacy.facade import FacadeTrace, profile_gateways
from rest_gauntlet.legacy.fixture import COPIES, differences
from rest_gauntlet.legacy.profiles import ApiContract, Profile, Records

pytestmark = pytest.mark.live

# They list a Python set, so the order is a matter of chance at each start of Part 1's server. The
# copies fix it for the units, but not for the statuses, which are classes.
UNORDERED = {"/api/generic/status/", "/api/units/all/"}


def in_any_order(value: Any) -> Any:
    if isinstance(value, dict):
        return {name: in_any_order(item) for name, item in value.items()}
    if isinstance(value, list):
        return sorted(json.dumps(in_any_order(item), sort_keys=True) for item in value)
    return value


async def test_every_operation_gives_the_same_text_as_part_1() -> None:
    traces: list[FacadeTrace] = []
    different, missing = [], set()
    async with (
        part1_gateways(WIDE)(KEY) as part1,
        profile_gateways(Profile.CLEAN, WIDE, trace=traces.append)(KEY) as clean,
    ):
        samples = LivePaths(part1)
        for operation in SPEC.operations:
            values = await samples.arguments(operation.path)
            if values is None:
                missing.add(operation.path)
                continue
            item = SPEC.document["paths"][operation.path]["get"]
            query: dict[str, int | str] = dict(required_query(operation.path))
            pages: list[Query] = [query]
            if any(p["name"] == "limit" for p in item.get("parameters", [])):
                pages = [query | {"limit": 20}, query | {"limit": 20, "offset": 20}]
            path = operation.path.format(**values)
            for page in pages:
                want, have = await part1.get(path, page), await clean.get(path, page)
                texts: list[Any] = [want.text, have.text]
                if path in UNORDERED:
                    texts = [in_any_order(json.loads(text)) for text in texts]
                if want.status_code != have.status_code or texts[0] != texts[1]:
                    different.append(f"{path} {page}")
    assert different == []
    assert missing == {f"{path}{{id}}/" for path in EMPTY}
    assert [trace.fault for trace in traces if trace.fault] == []


async def test_errors_and_redirects_are_the_same_too() -> None:
    async with (
        part1_gateways()(KEY) as part1,
        profile_gateways(Profile.CLEAN, WIDE)(KEY) as clean,
    ):
        for path, query in (
            ("/api/part/999999/", {}),
            ("/api/stock/", {"part": "not-a-number"}),
            ("/api/part/1", {"limit": 1}),
        ):
            want, have = await part1.get(path, query), await clean.get(path, query)
            assert (have.status_code, json.loads(have.text)) == (
                want.status_code,
                json.loads(want.text),
            )


async def test_the_model_sees_the_same_tools() -> None:
    spec = load_contract_spec(ApiContract.ORIGINAL)
    assert spec.sha256 == SPEC.sha256
    assert await definitions(spec) == await definitions(SPEC)


async def test_the_two_copies_list_units_in_the_same_order() -> None:
    async with (
        profile_gateways(Profile.CLEAN, WIDE)(KEY) as clean,
        profile_gateways(Profile.DIRTY, WIDE)(KEY) as dirty,
    ):
        assert (await clean.get("/api/units/all/")).text == (
            await dirty.get("/api/units/all/")
        ).text


@pytest.mark.parametrize("records", Records)
def test_the_copies_hold_what_was_recorded(records: Records) -> None:
    assert differences(COPIES[records]) == []
