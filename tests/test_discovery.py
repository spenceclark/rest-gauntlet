"""Strategy B's lookups and frozen search. Strategies C and D reuse both."""

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import FunctionToolset
from pydantic_ai.exceptions import ModelRetry
from pydantic_ai.messages import ToolCallPart
from runner.helpers import GOOD, LIMITS, STOCK, run_scripted

from rest_gauntlet.contracts import RunKey, RunOutcome, StrategyContext, StrategyId
from rest_gauntlet.spec import load_reduced_spec
from rest_gauntlet.strategies.discovery import DiscoveryStrategy, discovery_toolset, resources
from rest_gauntlet.strategies.openapi import SCHEMA_PREFIX, OpenApiReader
from rest_gauntlet.strategies.search import RESULT_LIMIT, OperationIndex, tokenise
from rest_gauntlet.stubs import stub_gateway_factory, stub_spec

SPEC = load_reduced_spec()
READER = OpenApiReader(SPEC.document, SPEC.operations)
SCHEMAS = SPEC.document["components"]["schemas"]
RANKINGS = json.loads((Path(__file__).parent / "data/search-rankings.json").read_bytes())


def compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def call(toolset: FunctionToolset[None], tool: str, /, **arguments: str) -> Any:
    function: Any = toolset.tools[tool].function
    return function(**arguments)


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("/api/order/po-line/{id}/", ["api", "order", "po", "line", "id"]),
        ("PurchaseOrderLineItem", ["purchase", "order", "line", "item"]),
        ("SKUs, IPN and part_detail", ["sku", "ipn", "part", "detail"]),
        ("Companies' addresses, batches and status", ["company", "address", "batch", "status"]),
        ("OAuth2", ["o", "auth", "2"]),
    ],
)
def test_tokenise(text: str, tokens: list[str]) -> None:
    assert tokenise(text) == tokens


def test_rankings_are_frozen() -> None:
    index = OperationIndex(READER)
    assert {query: list(index.search(query).operation_ids) for query in RANKINGS} == RANKINGS


def test_equal_scores_keep_manifest_order_and_results_are_limited() -> None:
    order = [operation.operation_id for operation in SPEC.operations]
    found = OperationIndex(READER).search("api")
    assert found.matches == 150
    assert len(found.operation_ids) == RESULT_LIMIT
    stub = stub_spec()
    # Only the path parameter's name matches, and both paths have the same shape.
    twins = OperationIndex(OpenApiReader(stub.document, stub.operations)).search("id")
    assert twins.operation_ids == ("part_retrieve", "stock_retrieve")
    assert order.index("part_list") < order.index("stock_list")


@pytest.mark.parametrize("query", ["", "the of", "zebra", "?!"])
def test_a_search_can_find_nothing(query: str) -> None:
    toolset = discovery_toolset(SPEC)
    assert call(toolset, "search_operations", query=query) == {"matches": 0, "results": []}


def test_resources_cover_every_operation_once() -> None:
    found = resources(SPEC)
    listed = [id_ for ids in found.values() for id_ in ids]
    assert sorted(listed) == sorted(op.operation_id for op in SPEC.operations)
    assert len(found) == 79
    assert found["/api/order/po-line/"] == ["order_po_line_list", "order_po_line_retrieve"]


def test_lookups_copy_the_document_and_fit_the_response_cap() -> None:
    for operation in SPEC.operations:
        excerpt = READER.operation_excerpt(operation.operation_id)
        assert excerpt["paths"] == {operation.path: SPEC.document["paths"][operation.path]}
        for name, schema in excerpt.get("components", {}).get("schemas", {}).items():
            assert schema == SCHEMAS[name]
        assert len(compact(excerpt)) < LIMITS.response_chars
    for name, schema in SCHEMAS.items():
        excerpt = READER.schema_excerpt(name)
        assert excerpt["components"]["schemas"][name] == schema
        assert len(compact(excerpt)) < LIMITS.response_chars


def test_reference_expansion() -> None:
    def names(excerpt: dict[str, Any]) -> list[str]:
        return list(excerpt["components"]["schemas"])

    listing = names(READER.operation_excerpt("order_po_line_list"))
    assert listing == ["PaginatedPurchaseOrderLineItemList", "PurchaseOrderLineItem"]
    # A record's own related records are left as references, but value lists are included.
    assert names(READER.operation_excerpt("stock_retrieve")) == ["StockItem", "Status2a7Enum"]
    # An array of rows, without a page around it.
    assert "AvailableTransition" in names(READER.operation_excerpt("order_po__transitions_list"))


def test_unknown_names_are_tool_errors() -> None:
    toolset = discovery_toolset(SPEC)
    with pytest.raises(ModelRetry, match="nope"):
        call(toolset, "get_operation", operation_id="nope")
    with pytest.raises(ModelRetry, match="Nope"):
        call(toolset, "get_schema", name="Nope")
    part = call(toolset, "get_schema", name="Part")
    assert call(toolset, "get_schema", name=f"{SCHEMA_PREFIX}Part") == part


def test_a_lookup_document_changes_lookups_only() -> None:
    document = copy.deepcopy(dict(SPEC.document))
    parameter = document["paths"]["/api/order/po-line/"]["get"]["parameters"][0]
    parameter |= {"x-test": "zebra", "description": "zebra"}
    row = document["components"]["schemas"]["PurchaseOrderLineItem"]
    row["properties"]["pk"] |= {"x-test": "yak", "description": "yak"}
    plain, enriched = discovery_toolset(SPEC), discovery_toolset(SPEC, document)

    found = compact(call(enriched, "get_operation", operation_id="order_po_line_list"))
    assert '"x-test":"zebra"' in found
    assert '"x-test":"yak"' in found
    assert '"x-test":"yak"' in compact(call(enriched, "get_schema", name="PurchaseOrderLineItem"))
    assert call(enriched, "list_resources") == call(plain, "list_resources")
    for query in [*RANKINGS, "zebra", "yak"]:
        assert call(enriched, "search_operations", query=query) == call(
            plain, "search_operations", query=query
        )


async def test_the_interface_is_frozen() -> None:
    """Everything a model can see before it searches. A change here must be made on purpose."""
    key = RunKey(case_id="c", strategy=StrategyId.B, model="m", attempt=1)
    seen = []
    async with stub_gateway_factory(LIMITS)(key) as gateway:
        for _ in range(2):
            async with DiscoveryStrategy().open(StrategyContext(gateway, SPEC)) as bundle:
                tools = [
                    [tool.name, tool.function_schema.description, tool.function_schema.json_schema]
                    for toolset in bundle.toolsets
                    if isinstance(toolset, FunctionToolset)
                    for tool in toolset.tools.values()
                ]
                seen.append(compact([bundle.instructions, tools, resources(SPEC)]))
    assert seen[0] == seen[1]
    assert seen[0].startswith('["Answer the question using the API.')
    digest = hashlib.sha256(seen[0].encode()).hexdigest()
    assert digest == "e402eb1cbdfd3a61c9564b17e0ddac975e47b37f7b5fc4eea873de60b57f4698"


async def test_guidance_follows_the_instructions() -> None:
    key = RunKey(case_id="c", strategy=StrategyId.C, model="m", attempt=1)
    async with stub_gateway_factory(LIMITS)(key) as gateway:
        context = StrategyContext(gateway, SPEC)
        async with (
            DiscoveryStrategy().open(context) as plain,
            DiscoveryStrategy(StrategyId.C, guidance="Skill.").open(context) as guided,
        ):
            assert guided.instructions == f"{plain.instructions}\n\nSkill."


async def test_a_run_discovers_then_requests() -> None:
    record = await run_scripted(
        ToolCallPart("list_resources", {}),
        ToolCallPart("search_operations", {"query": "stock"}),
        ToolCallPart("get_operation", {"operation_id": "stock"}),
        ToolCallPart("get_operation", {"operation_id": "stock_list"}),
        STOCK,
        GOOD,
        strategy=DiscoveryStrategy(),
    )
    assert record.outcome is RunOutcome.COMPLETED
    assert record.key.strategy is StrategyId.B
    assert [call.failed for call in record.tool_calls] == [False, False, True, False, False]
    assert [event.path for event in record.gateway_events] == ["/api/stock/"]
