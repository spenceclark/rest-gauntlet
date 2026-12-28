"""Strategy B: look the API up on demand. C and D are the same adapter with one addition each.

The choices here are frozen and explained in docs/discovery.md.
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

from pydantic_ai import FunctionToolset
from pydantic_ai.exceptions import ModelRetry

from rest_gauntlet.contracts import ReducedSpec, StrategyBundle, StrategyContext, StrategyId

from .get_tool import get_toolset
from .openapi import SCHEMA_PREFIX, OpenApiReader
from .search import OperationIndex

INSTRUCTIONS = """\
Answer the question using the API.

Its documentation is available through tools. Find operations with list_resources or \
search_operations, read how one works with get_operation, and look up any other schema it refers \
to with get_schema. Then send requests with api_get."""


class DiscoveryStrategy:
    """`guidance` follows the instructions, for strategy C.

    `lookup_document` replaces the document that get_operation and get_schema read, for strategy
    D. Resources and search always use the original spec, so results are the same in B, C and D.
    """

    def __init__(
        self,
        id: StrategyId = StrategyId.B,
        *,
        guidance: str | None = None,
        lookup_document: Mapping[str, Any] | None = None,
    ) -> None:
        self._id = id
        self._instructions = f"{INSTRUCTIONS}\n\n{guidance}" if guidance else INSTRUCTIONS
        self._lookup_document = lookup_document

    @property
    def id(self) -> StrategyId:
        return self._id

    @asynccontextmanager
    async def open(self, context: StrategyContext) -> AsyncIterator[StrategyBundle]:
        yield StrategyBundle(
            instructions=self._instructions,
            toolsets=(
                discovery_toolset(context.spec, self._lookup_document),
                get_toolset(context.gateway),
            ),
        )


def discovery_toolset(
    spec: ReducedSpec, lookup_document: Mapping[str, Any] | None = None
) -> FunctionToolset[None]:
    original = OpenApiReader(spec.document, spec.operations)
    index = OperationIndex(original)
    lookup = OpenApiReader(lookup_document or spec.document, spec.operations)
    toolset: FunctionToolset[None] = FunctionToolset(max_retries=100)

    @toolset.tool_plain
    def list_resources() -> dict[str, list[str]]:
        """List every resource in the API, with the IDs of its operations."""
        return resources(spec)

    @toolset.tool_plain
    def search_operations(query: str) -> dict[str, Any]:
        """Search operations by keyword. Returns the best matches first.

        Args:
            query: Words to look for in names, descriptions, parameters and response fields.
        """
        found = index.search(query)
        results = [_summary(original, id_) for id_ in found.operation_ids]
        return {"matches": found.matches, "results": results}

    @toolset.tool_plain
    def get_operation(operation_id: str) -> dict[str, Any]:
        """Get the OpenAPI definition of one operation, with its response schema.

        Args:
            operation_id: An ID from list_resources or search_operations.
        """
        try:
            return lookup.operation_excerpt(operation_id)
        except KeyError:
            raise ModelRetry(f"there is no operation with the ID {operation_id!r}") from None

    @toolset.tool_plain
    def get_schema(name: str) -> dict[str, Any]:
        """Get the OpenAPI definition of one schema.

        Args:
            name: The schema's name, as it appears after #/components/schemas/ in a $ref.
        """
        try:
            return lookup.schema_excerpt(name.removeprefix(SCHEMA_PREFIX))
        except KeyError:
            raise ModelRetry(f"there is no schema named {name!r}") from None

    return toolset


def resources(spec: ReducedSpec) -> dict[str, list[str]]:
    """A resource is a path up to its first parameter."""
    found: dict[str, list[str]] = {}
    for operation in spec.operations:
        found.setdefault(operation.path.partition("{")[0], []).append(operation.operation_id)
    return found


def _summary(reader: OpenApiReader, operation_id: str) -> dict[str, str]:
    summary = {"operation_id": operation_id, "path": reader.operation(operation_id).path}
    if schemas := reader.response_schemas(operation_id):
        summary["returns"] = schemas[-1]
    if description := reader.get(operation_id).get("description"):
        summary["description"] = description.partition("\n")[0]
    return summary
