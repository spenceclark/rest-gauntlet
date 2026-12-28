"""Strategies C and D as they will run, with the locked fact register."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import FunctionToolset
from runner.helpers import LIMITS

from rest_gauntlet.contracts import RunKey, StrategyContext, StrategyId
from rest_gauntlet.facts import check_parity, load_facts
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.discovery import DiscoveryStrategy
from rest_gauntlet.strategies.domain import (
    FACT_MAP_PATH,
    OVERLAY_PATH,
    SKILL_PATH,
    build,
    outputs,
    overlay_strategy,
    skill_strategy,
)
from rest_gauntlet.stubs import stub_gateway_factory

SPEC = load_reduced_spec()
REGISTER = load_facts()
QUERIES = json.loads((Path(__file__).parent / "data/search-rankings.json").read_bytes())
SCHEMAS = SPEC.document["components"]["schemas"]


async def opened(strategy: DiscoveryStrategy) -> tuple[str, dict[str, Any]]:
    """The instructions, and each tool's description and function."""
    key = RunKey(case_id="c", strategy=strategy.id, model="m", attempt=1)
    async with (
        stub_gateway_factory(LIMITS)(key) as gateway,
        strategy.open(StrategyContext(gateway, SPEC)) as bundle,
    ):
        tools = {
            name: tool
            for toolset in bundle.toolsets
            if isinstance(toolset, FunctionToolset)
            for name, tool in toolset.tools.items()
        }
        return bundle.instructions, tools


def compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def test_committed_files_match_the_register() -> None:
    assert {p: p.read_bytes() for p in (SKILL_PATH, OVERLAY_PATH, FACT_MAP_PATH)} == outputs(
        build()
    )


def test_skill_and_overlay_use_the_same_facts() -> None:
    fact_map = json.loads(FACT_MAP_PATH.read_bytes())
    overlay_ids = [id_ for ids in fact_map["overlay"].values() for id_ in ids]
    check_parity(REGISTER, fact_map["skill"], overlay_ids)
    with pytest.raises(ValueError, match="overlay"):
        check_parity(REGISTER, fact_map["skill"], overlay_ids[:1])
    shown = SKILL_PATH.read_text("utf-8") + OVERLAY_PATH.read_text("utf-8")
    assert [id_ for id_ in REGISTER.ids if id_ in shown] == []


async def test_c_adds_only_the_skill_to_b() -> None:
    plain, tools = await opened(DiscoveryStrategy())
    guided, guided_tools = await opened(skill_strategy())
    assert skill_strategy().id is StrategyId.C
    assert guided == f"{plain}\n\n{SKILL_PATH.read_text('utf-8')}"
    for fact in REGISTER.facts:
        assert f"\n- {fact.statement}\n" in guided
    assert list(guided_tools) == list(tools)
    for name in ("Part", "StockItem"):
        assert guided_tools["get_schema"].function(name) == tools["get_schema"].function(name)


async def test_d_annotates_lookups_and_nothing_else() -> None:
    plain, tools = await opened(DiscoveryStrategy())
    same, enriched = await opened(overlay_strategy())
    assert overlay_strategy().id is StrategyId.D
    assert same == plain
    assert list(enriched) == list(tools)
    assert enriched["list_resources"].function() == tools["list_resources"].function()
    words = {word for fact in REGISTER.facts for word in fact.statement.split()}
    for query in [*QUERIES, *sorted(words)]:
        expected = tools["search_operations"].function(query)
        assert enriched["search_operations"].function(query) == expected


async def test_every_annotation_reaches_the_model_within_the_cap() -> None:
    _, tools = await opened(overlay_strategy())
    operations = {
        op.operation_id: tools["get_operation"].function(op.operation_id) for op in SPEC.operations
    }
    schemas = {name: tools["get_schema"].function(name) for name in SCHEMAS}
    for excerpt in [*operations.values(), *schemas.values()]:
        assert len(compact(excerpt)) < LIMITS.response_chars
    for fact in REGISTER.facts:
        for affected in fact.affects:
            for at in affected.locations():
                if at.operation:
                    path = next(
                        op.path for op in SPEC.operations if op.operation_id == at.operation
                    )
                    item = operations[at.operation]["paths"][path]["get"]
                    (node,) = [p for p in item["parameters"] if p["name"] == at.parameter]
                else:
                    assert at.schema_name
                    shown = schemas[at.schema_name]["components"]["schemas"][at.schema_name]
                    node = shown["properties"][at.property]
                assert affected.note in node["x-note"]
                if affected.semantic_type:
                    assert node["x-semantic-type"] == affected.semantic_type
