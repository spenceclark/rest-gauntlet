"""The Enterprise profile for the facts' behaviour tests: whole lists and read-only SQL.

An agent meets the legacy contract over the modified records, so the facts are tested there.
"""

import asyncio
import json
import os
import subprocess
from collections.abc import Callable
from functools import cache
from typing import Any

from test_live import KEY, WIDE

from rest_gauntlet.contracts import ApiGateway, Query, ReducedSpec
from rest_gauntlet.legacy.contract import load_contract_spec
from rest_gauntlet.legacy.facade import FacadeTrace, profile_gateways
from rest_gauntlet.legacy.fixture import COPIES, Copy
from rest_gauntlet.legacy.profiles import Profile

type Row = dict[str, Any]

# Other threads read the same copy, and speed is not what is tested here.
MANY = WIDE.model_copy(
    update={"target_requests": 20_000, "target_seconds": 7200, "target_request_seconds": 60}
)
PAGE = 25
"""The most rows that the warehouse's and production's lists give at once."""


class Api:
    """Blocking, so that the tests read as a list of comparisons. Use inside `open_api`."""

    def __init__(self, gateway: ApiGateway, runner: asyncio.Runner, spec: ReducedSpec) -> None:
        self._gateway = gateway
        self._runner = runner
        self.paths = {op.operation_id: op.path for op in spec.operations}
        gets = {id_: spec.document["paths"][path]["get"] for id_, path in self.paths.items()}
        self._parameters = {
            id_: {p["name"] for p in get.get("parameters", ())} for id_, get in gets.items()
        }

    def status(self, operation: str, **query: Any) -> int:
        return self._runner.run(self._gateway.get(self.paths[operation], query)).status_code

    def get(self, operation: str, /, **query: Any) -> Any:
        """`operation` is a legacy operation ID. Arguments in its path come out of `query`."""
        return self._runner.run(self._get(operation, query))

    async def _get(self, operation: str, query: Query) -> Any:
        path, rest = self.paths[operation], dict(query)
        for name in [name for name in rest if f"{{{name}}}" in path]:
            path = path.replace(f"{{{name}}}", str(rest.pop(name)))
        # An unchanged operation ignores a name that it does not have, which would hide a mistake.
        assert rest.keys() <= self._parameters[operation], (operation, rest)
        response = await self._gateway.get(path, rest)
        assert response.status_code == 200, (path, rest, response.text[:500])
        return json.loads(response.text)

    def count(self, operation: str, /, **query: Any) -> int:
        size = {"page_size": 1} if self.numbered(operation) else {"limit": 1}
        found = self.get(operation, **size, **query)
        count = found["total_rows" if self.numbered(operation) else "count"]
        assert isinstance(count, int)
        return count

    def takes(self, operation: str, *names: str) -> bool:
        return not self._parameters[operation].isdisjoint(names)

    def numbered(self, operation: str) -> bool:
        return self.takes(operation, "page")

    def rows(self, operation: str, /, **query: Any) -> list[Row]:
        """Every matching record, from as many pages as it takes."""
        if not self.numbered(operation):
            page = self.get(operation, limit=10_000, **query)
            assert page["next"] is None
            whole: list[Row] = page["results"]
            return whole
        return self._runner.run(self._numbered(operation, query))

    async def _numbered(self, operation: str, query: Query) -> list[Row]:
        first = await self._get(operation, {**query, "page_size": PAGE})
        last = -(-first["total_rows"] // PAGE)
        rest = await asyncio.gather(
            *(
                self._get(operation, {**query, "page_size": PAGE, "page": page})
                for page in range(2, last + 1)
            )
        )
        found = [row for page in (first, *rest) for row in page["results"]]
        assert len(found) == first["total_rows"]
        return found

    @cache  # noqa: B019 - one object for the whole module
    def all(self, operation: str) -> list[Row]:
        found = self.rows(operation)
        assert found
        return found


class open_api:
    """A context manager, so that a script can use it too."""

    def __init__(self, profile: Profile = Profile.ENTERPRISE) -> None:
        self._profile = profile
        self._runner = asyncio.Runner()
        self.traces: list[FacadeTrace] = []

    def __enter__(self) -> Api:
        self._opened = profile_gateways(self._profile, MANY, trace=self.traces.append)(KEY)
        gateway = self._runner.run(self._opened.__aenter__())
        return Api(gateway, self._runner, load_contract_spec(self._profile.contract))

    def __exit__(self, *error: object) -> None:
        self._runner.run(self._opened.__aexit__(None, None, None))
        self._runner.close()
        assert [trace.fault for trace in self.traces if trace.fault] == []


def query_sql(copy: Copy, sql: str) -> Any:
    """As the read-only SQL user. The password goes through the environment, not the arguments."""
    password = json.loads(copy.secrets_path.read_bytes())["sql_password"]
    command = f"docker exec -e PGPASSWORD {copy.project}-db-1 psql -X -A -t"
    options = ["-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1", "-U", "gauntlet_sql", "-d", "inventree"]
    done = subprocess.run(
        [*command.split(), *options, "-c", sql],
        capture_output=True,
        check=True,
        env={**os.environ, "PGPASSWORD": password},
    )
    return json.loads(done.stdout)


def rows(sql: str, copy: Copy = COPIES[Profile.ENTERPRISE.records]) -> list[Any]:
    found = query_sql(copy, f"select coalesce(json_agg(r), '[]') from ({sql}) r")
    assert isinstance(found, list)
    return found


def one(sql: str) -> Any:
    """The only column of the only row. Fails if there is no row."""
    (row,) = rows(sql)
    (value,) = row.values()
    assert value is not None
    return value


def day_first(date: str | None) -> str | None:
    """A date from SQL as the sales team writes it."""
    return "/".join(reversed(date.split("-"))) if date else None


def number(text: str | None) -> int | None:
    """The ID in a warehouse record, which has to be text."""
    assert text is None or (isinstance(text, str) and str(int(text)) == text), text
    return None if text is None else int(text)


PROBES: dict[str, Callable[[Api], None]] = {}
"""Fact ID to its behaviour test, filled as the `probes_*` modules are imported."""


def probe(function: Callable[[Api], None]) -> Callable[[Api], None]:
    PROBES[function.__name__.replace("_", "-")] = function
    return function
