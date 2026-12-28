"""The generic GET tool. Strategies A to D must all use this one."""

from typing import Any

from pydantic_ai import FunctionToolset
from pydantic_ai.exceptions import ModelRetry

from rest_gauntlet.contracts import ApiGateway, RequestDenied, TargetRequestFailed


def get_toolset(gateway: ApiGateway) -> FunctionToolset[None]:
    toolset: FunctionToolset[None] = FunctionToolset(max_retries=100)

    @toolset.tool_plain
    async def api_get(
        path: str, query: dict[str, str | int | float | bool] | None = None
    ) -> dict[str, Any]:
        """Send one GET request to the API.

        Args:
            path: The full path, with path parameters filled in, such as /api/part/1/.
            query: Query parameters.
        """
        try:
            response = await gateway.get(path, query)
        except (RequestDenied, TargetRequestFailed) as error:
            raise ModelRetry(str(error)) from error
        result: dict[str, Any] = {"status": response.status_code, "body": response.text}
        if response.truncated:
            result["truncated"] = True
        return result

    return toolset
