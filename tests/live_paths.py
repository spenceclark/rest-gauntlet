"""Real paths for the operations of the reduced spec, using records in the running fixture."""

import json
from typing import Any

from rest_gauntlet.contracts import ApiGateway, Query

# Detail paths that take a part, because their own collection has no key or does not exist.
_PART_KEYED = {"/api/part/thumbs/": "/api/part/", "/api/pricing/part/": "/api/part/"}
# The one endpoint with required query parameters.
_REQUIRED: dict[str, Query] = {"/api/instance-info/": {"model_type": "part", "model_id": 1}}


class LivePaths:
    def __init__(self, gateway: ApiGateway) -> None:
        self._gateway = gateway
        self._rows: dict[str, dict[str, Any] | None] = {}

    async def _first(self, collection: str) -> dict[str, Any] | None:
        if collection not in self._rows:
            body = json.loads((await self._gateway.get(collection, {"limit": 1})).text)
            rows = body["results"] if isinstance(body, dict) else body
            self._rows[collection] = rows[0] if rows else None
        return self._rows[collection]

    async def arguments(self, path: str) -> dict[str, Any] | None:
        """A value for each placeholder, or None if the fixture has no such record."""
        values: dict[str, Any] = {}
        while "{" in path:
            collection, _, rest = path.partition("{")
            name, _, rest = rest.partition("}")
            if name == "statusmodel":
                values[name] = "StockStatus"
            else:
                row = await self._first(_PART_KEYED.get(collection, collection))
                if row is None:
                    return None
                by_key = name in {"key", "plugin"}
                values[name] = row["key"] if by_key else row.get("pk", row.get("id"))
            path = f"{collection}{values[name]}{rest}"
        return values


def required_query(path: str) -> dict[str, Any]:
    return dict(_REQUIRED.get(path, {}))
