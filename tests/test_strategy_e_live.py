"""Every tool strategy E generates, against the running fixture: uv run pytest -m live

Reads only. No model is called.
"""

import json
from typing import Any

import pytest
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from runner.helpers import LIMITS
from test_live import KEY, SPEC, WIDE, gateways

from rest_gauntlet.contracts import StrategyContext
from rest_gauntlet.strategies.generated_tools import GeneratedTools

pytestmark = pytest.mark.live


async def test_every_tool_returns_what_the_api_sent() -> None:
    context = RunContext[None](deps=None, model=TestModel(), usage=RunUsage())
    ids: dict[str, int] = {}
    different = []
    async with (
        gateways(WIDE)(KEY) as gateway,
        GeneratedTools().open(StrategyContext(gateway, SPEC)) as bundle,
    ):
        (toolset,) = bundle.toolsets
        tools = await toolset.get_tools(context)
        for operation in SPEC.operations:
            name = operation.operation_id.split("__")[0]
            item = SPEC.document["paths"][operation.path]["get"]
            arguments: dict[str, Any] = {}
            if any(p["name"] == "limit" for p in item.get("parameters", [])):
                arguments["limit"] = 20
            query, path = dict(arguments), operation.path
            if "{id}" in path:
                collection = path.partition("{id}")[0]
                if collection not in ids:
                    listed = json.loads((await gateway.get(collection, {"limit": 1})).text)
                    # Thumbnails have no key of their own. Their detail path takes a part.
                    ids[collection] = listed["results"][0].get("pk", ids.get("/api/part/"))
                arguments["id"] = ids[collection]
                path = path.replace("{id}", str(ids[collection]))
            sent = json.loads((await gateway.get(path, query)).text)
            if await toolset.call_tool(name, arguments, context, tools[name]) != sent:
                different.append(name)
    assert different == []


@pytest.mark.parametrize(
    ("name", "arguments"), [("stock_list", {"limit": 100}), ("order_po_list", {})]
)
async def test_the_response_cap_leaves_a_readable_result(
    name: str, arguments: dict[str, Any]
) -> None:
    context = RunContext[None](deps=None, model=TestModel(), usage=RunUsage())
    async with (
        gateways()(KEY) as gateway,
        GeneratedTools().open(StrategyContext(gateway, SPEC)) as bundle,
    ):
        (toolset,) = bundle.toolsets
        tools = await toolset.get_tools(context)
        result = await toolset.call_tool(name, arguments, context, tools[name])
    assert (result["status"], result["truncated"]) == (200, True)
    assert len(result["body"]) == LIMITS.response_chars
