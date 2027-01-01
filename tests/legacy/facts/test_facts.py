"""The register, and strategies C and D as they will run on it. Offline."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import FunctionToolset
from runner.helpers import LIMITS

from rest_gauntlet.benchmark.setup import ROOT
from rest_gauntlet.contracts import RunKey, StrategyContext, StrategyId
from rest_gauntlet.facts import Fact, check_parity
from rest_gauntlet.legacy import facts
from rest_gauntlet.legacy.contract import load_contract_spec
from rest_gauntlet.legacy.facts import (
    FACT_MAP_PATH,
    SKILL_PATH,
    load_facts,
    outputs,
    overlay_strategy,
    skill_strategy,
)
from rest_gauntlet.legacy.profiles import ApiContract
from rest_gauntlet.strategies.discovery import DiscoveryStrategy
from rest_gauntlet.stubs import stub_gateway_factory

from . import probes_contract, probes_merger, probes_original  # noqa: F401 - they fill PROBES
from .survey import PROBES

REGISTER = load_facts()
SPEC = load_contract_spec(ApiContract.LEGACY)
SCHEMAS = SPEC.document["components"]["schemas"]
TEXTS = {fact.id: (fact.statement, *(a.note for a in fact.affects)) for fact in REGISTER.facts}


async def opened(strategy: DiscoveryStrategy) -> tuple[str, dict[str, Any]]:
    """The instructions, and each tool's function."""
    key = RunKey(case_id="c", strategy=strategy.id, model="m", attempt=1)
    async with (
        stub_gateway_factory(LIMITS)(key) as gateway,
        strategy.open(StrategyContext(gateway, SPEC)) as bundle,
    ):
        tools = {
            name: tool.function
            for toolset in bundle.toolsets
            if isinstance(toolset, FunctionToolset)
            for name, tool in toolset.tools.items()
        }
        return bundle.instructions, tools


# The register


def test_every_fact_has_a_behaviour_test() -> None:
    assert set(PROBES) == set(REGISTER.ids)


@pytest.mark.parametrize("fact", REGISTER.facts, ids=lambda fact: fact.id)
def test_every_affected_field_is_in_the_legacy_document(fact: Fact) -> None:
    for affected in fact.affects:
        for location in affected.locations():
            # Beside a bare reference, OpenAPI 3.0 ignores other keys.
            assert "$ref" not in location.find(SPEC.document)


def test_names_are_those_of_the_legacy_contract() -> None:
    gets = [path["get"] for path in SPEC.document["paths"].values()]
    known = {p["name"] for get in gets for p in get.get("parameters", ())}
    for schema in SCHEMAS.values():
        known |= set(schema.get("properties", {}))
    known |= {"null", "true", "false", "_before", "_after", "Before", "After"}
    for id_, texts in TEXTS.items():
        for name in re.findall(r"`([^`]+)`", " ".join(texts)):
            assert name.split("=")[0] in known, (id_, name)
        # Operations have other names in the lookups, so the text describes them instead.
        assert not re.search(r"\b\w+_(list|retrieve|get)\b", " ".join(texts)), id_


def test_wording_stands_alone() -> None:
    for texts in TEXTS.values():
        for text in texts:
            assert text.endswith(".")
            assert not any(re.search(rf"\b{id_}\b", text) for id_ in REGISTER.ids if "-" in id_)


def test_facts_from_our_own_documents_quote_them() -> None:
    """The other quotes are from InvenTree, and the live tests check those."""
    ours = [fact for fact in REGISTER.facts if fact.source.path.startswith("docs/legacy-")]
    assert len(ours) > 10
    for fact in ours:
        text = (ROOT / fact.source.path).read_text(encoding="utf-8")
        assert " ".join(fact.source.quote.split()) in " ".join(text.split()), fact.id


def test_an_unlocked_edit_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    edited = tmp_path / "facts.yaml"
    edited.write_bytes(facts.REGISTER_PATH.read_bytes() + b"# edited\n")
    monkeypatch.setattr(facts, "REGISTER_PATH", edited)
    with pytest.raises(ValueError, match="does not match"):
        load_facts()


# The strategies


def test_committed_files_match_the_register() -> None:
    files = outputs(REGISTER)
    assert {path: path.read_bytes() for path in files} == files


def test_c_and_d_carry_the_same_facts() -> None:
    fact_map = json.loads(FACT_MAP_PATH.read_bytes())
    overlay_ids = [id_ for ids in fact_map["overlay"].values() for id_ in ids]
    check_parity(REGISTER, fact_map["skill"], overlay_ids)
    shown = b"".join(data for path, data in outputs(REGISTER).items() if path != FACT_MAP_PATH)
    assert [id_ for id_ in REGISTER.ids if id_.encode() in shown] == []


async def test_c_adds_only_the_skill_to_b() -> None:
    plain, tools = await opened(DiscoveryStrategy())
    guided, guided_tools = await opened(skill_strategy())
    assert skill_strategy().id is StrategyId.C
    assert guided == f"{plain}\n\n{SKILL_PATH.read_text('utf-8')}"
    for fact in REGISTER.facts:
        assert f"\n- {fact.statement}\n" in guided
    assert list(guided_tools) == list(tools)
    for name in ("Part", "StockItem", "SalesOrder"):
        assert guided_tools["get_schema"](name) == tools["get_schema"](name)


async def test_d_annotates_lookups_and_nothing_else() -> None:
    plain, tools = await opened(DiscoveryStrategy())
    same, enriched = await opened(overlay_strategy())
    assert overlay_strategy().id is StrategyId.D
    assert same == plain
    assert list(enriched) == list(tools)
    assert enriched["list_resources"]() == tools["list_resources"]()
    for query in sorted({word for fact in REGISTER.facts for word in fact.statement.split()}):
        assert enriched["search_operations"](query) == tools["search_operations"](query)


async def test_every_annotation_reaches_the_model_within_the_cap() -> None:
    _, tools = await opened(overlay_strategy())
    ids = [op.operation_id for op in SPEC.operations]
    operations = {id_: tools["get_operation"](id_) for id_ in ids}
    schemas = {name: tools["get_schema"](name) for name in SCHEMAS}
    for excerpt in [*operations.values(), *schemas.values()]:
        size = len(json.dumps(excerpt, separators=(",", ":"), ensure_ascii=False))
        assert size < LIMITS.response_chars
    paths = {op.operation_id: op.path for op in SPEC.operations}
    for fact in REGISTER.facts:
        for affected in fact.affects:
            for at in affected.locations():
                if at.operation:
                    get = operations[at.operation]["paths"][paths[at.operation]]["get"]
                    (node,) = [p for p in get["parameters"] if p["name"] == at.parameter]
                else:
                    assert at.schema_name
                    shown = schemas[at.schema_name]["components"]["schemas"][at.schema_name]
                    node = shown["properties"][at.property]
                assert affected.note in node["x-note"]
                if affected.semantic_type:
                    assert node["x-semantic-type"] == affected.semantic_type
