"""Two disposable copies of the pinned fixture, one for each version of the records.

Each has its own containers, volumes, ports and database passwords. Part 1's fixture is only read:
its snapshot and uploaded files are mounted read-only, and its containers are never touched.

Once a copy is ready, its tables are sealed: a trigger refuses every write except to the few
tables that InvenTree itself changes when it starts or when a token is used.
"""

import importlib.util
import json
import os
import secrets
import time
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

import httpx2
from pydantic import SecretStr

from rest_gauntlet.benchmark.setup import ROOT

from .profiles import Records

HOME = Path(os.environ.get("REST_GAUNTLET_LEGACY_HOME", Path.home() / ".rest-gauntlet" / "legacy"))
COMPOSE = ROOT / "fixture/legacy/compose.yaml"
# Written by the recipe, and applied in one transaction. See docs/legacy-plan.md.
RECIPE = ROOT / "fixture/legacy/recipe.sql"
LOCK = ROOT / "fixture/legacy/lock.json"
API_VERSION = 608


class Copy(NamedTuple):
    records: Records
    api_port: int
    sql_port: int

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.api_port}"

    @property
    def project(self) -> str:
        return f"rest-gauntlet-legacy-{self.records}"

    @property
    def secrets_path(self) -> Path:
        """Database passwords. Never load this in a process that serves an agent."""
        return HOME / "fixture" / self.records / "database.json"

    @property
    def api_secrets_path(self) -> Path:
        """The API token, apart so that serving an agent never reads a database password."""
        return HOME / "fixture" / self.records / "api.json"


COPIES = {
    Records.ORIGINAL: Copy(Records.ORIGINAL, 8618, 55442),
    Records.MODIFIED: Copy(Records.MODIFIED, 8628, 55452),
}


def api_token(copy: Copy) -> SecretStr:
    """The copy's own token for the read-only user. `build` must have run once."""
    return SecretStr(_read(copy.api_secrets_path)["api_token"])


@cache
def _part1() -> ModuleType:
    """Part 1's fixture script, for its pins and its list of tables that change by themselves."""
    spec = importlib.util.spec_from_file_location("part1_fixture", ROOT / "fixture/fixture.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _secrets(path: Path, *names: str) -> dict[str, Any]:
    """Made up once for each copy, and kept."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({name: secrets.token_urlsafe(36) for name in names}, indent=2)
        path.write_text(text, encoding="utf-8")
    return _read(path)


def _database_secrets(copy: Copy) -> dict[str, Any]:
    return _secrets(copy.secrets_path, "db_password", "sql_password", "secret_key")


def compose(copy: Copy, *args: str, stdin: str | None = None) -> str:
    part1, keys = _part1(), _database_secrets(copy)
    env = os.environ | {
        "INVENTREE_IMAGE": _read(part1.LOCK)["image"]["id"],
        "POSTGRES_IMAGE": part1.POSTGRES,
        "API_ORIGIN": copy.origin,
        "API_PORT": str(copy.api_port),
        "SQL_PORT": str(copy.sql_port),
        "DB_PASSWORD": keys["db_password"],
        "SECRET_KEY": keys["secret_key"],
        "SNAPSHOT_DIR": part1.SNAPSHOT.parent.as_posix(),
    }
    command = ("docker", "compose", "-p", copy.project, "-f", COMPOSE)
    output: str = part1.run(*command, *args, stdin=stdin, env=env)
    return output


def psql(copy: Copy, sql: str, database: str = "inventree") -> str:
    """Runs as the owner of the database, so only this module and the recipe may use it."""
    options = ("-X", "-A", "-t", "-q", "-v", "ON_ERROR_STOP=1")
    return compose(
        copy, "exec", "-T", "db", "psql", *options, "-U", "inventree", "-d", database, stdin=sql
    )


def build(copy: Copy) -> dict[str, str]:
    """Restores the snapshot, applies the recipe to the modified copy, starts it and seals it.

    Replaces whatever the copy held. Returns its table fingerprints.
    """
    part1 = _part1()
    if part1.sha256(part1.SNAPSHOT) != _read(part1.LOCK)["snapshot_sha256"]:
        raise RuntimeError(f"{part1.SNAPSHOT} is not the snapshot recorded in {part1.LOCK}")
    compose(copy, "up", "-d", "--wait", "db")
    compose(copy, "rm", "--stop", "--force", "server")
    password = _database_secrets(copy)["sql_password"]
    token = _secrets(copy.api_secrets_path, "api_token")["api_token"]
    psql(copy, _CREATE_DATABASE.format(password=password), database="postgres")
    compose(
        copy,
        *("exec", "-T", "db", "pg_restore", "-U", "inventree", "-d", "inventree"),
        *("--exit-on-error", "--jobs", "2", f"/snapshot/{part1.SNAPSHOT.name}"),
    )
    if copy.records is Records.MODIFIED and RECIPE.exists():
        psql(copy, f"BEGIN;\n{RECIPE.read_text(encoding='utf-8')}\nCOMMIT;")
    # InvenTree checks the snapshot's own token against Part 1's secret key, which copies lack.
    psql(
        copy,
        f"UPDATE users_apitoken SET key = '{token}', token_version = 1, hmac_digest = NULL "
        "WHERE name = 'gauntlet';",
    )
    psql(copy, "ANALYZE")
    start(copy)
    psql(copy, _seal_sql(copy))
    return fingerprints(copy)


def start(copy: Copy) -> None:
    compose(copy, "up", "-d", "server")
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            reply = httpx2.get(f"{copy.origin}/api/", timeout=5)
            if reply.status_code == 200:
                if (version := reply.json()["apiVersion"]) != API_VERSION:
                    raise RuntimeError(f"{copy.origin} serves API {version}, not {API_VERSION}")
                return
        except httpx2.TransportError:
            pass
        time.sleep(1)
    raise RuntimeError(f"the server did not start. See: docker logs {copy.project}-server-1")


def stop(copy: Copy) -> None:
    """Stops the containers and keeps the data."""
    compose(copy, "stop")


def tables(copy: Copy) -> list[str]:
    return psql(
        copy, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    ).split()


def fingerprints(copy: Copy) -> dict[str, str]:
    """Row count and content hash of each table, computed as Part 1's `lock.json` does."""
    part1 = _part1()
    selects = (
        f"SELECT '{name}', count(*), encode(sha256(convert_to(coalesce(string_agg("
        f"t::text, E'\\n' ORDER BY t::text COLLATE \"C\"), ''), 'UTF8')), 'hex') "
        f'FROM public."{name}" t {part1.ROW_FILTERS.get(name, "")}'
        for name in tables(copy)
        if name not in part1.VOLATILE
    )
    rows = psql(copy, "SET TIME ZONE 'UTC';\n" + "\nUNION ALL\n".join(selects)).splitlines()
    return {name: f"{count} {digest}" for name, count, digest in (row.split("|") for row in rows)}


def expected(records: Records) -> dict[str, str]:
    """What `fingerprints` must return: Part 1's hashes, plus the recipe's changes to them."""
    found: dict[str, str] = dict(_read(_part1().LOCK)["tables"])
    if records is Records.MODIFIED and LOCK.exists():
        found |= _read(LOCK)["changed_tables"]
    return found


def differences(copy: Copy) -> list[str]:
    want, have = expected(copy.records), fingerprints(copy)
    return sorted(name for name in want | have if want.get(name) != have.get(name))


_CREATE_DATABASE = """
DROP DATABASE IF EXISTS inventree WITH (FORCE);
CREATE DATABASE inventree;
SELECT 'CREATE ROLE gauntlet_sql LOGIN' WHERE NOT EXISTS
    (SELECT FROM pg_roles WHERE rolname = 'gauntlet_sql') \\gexec
ALTER ROLE gauntlet_sql PASSWORD '{password}';
ALTER ROLE gauntlet_sql SET default_transaction_read_only = on;
ALTER ROLE gauntlet_sql SET timezone = 'UTC';
REVOKE ALL ON DATABASE inventree FROM PUBLIC;
GRANT CONNECT ON DATABASE inventree TO gauntlet_sql;
"""


def _seal_sql(copy: Copy) -> str:
    """Part 1's snapshot already has the read grants, so this only adds the triggers."""
    part1 = _part1()
    # InvenTree keeps its own bookkeeping in the settings table, and its fingerprint leaves it out.
    open_tables = part1.VOLATILE | set(part1.ROW_FILTERS)
    triggers = (
        f'CREATE TRIGGER rest_gauntlet_seal BEFORE INSERT OR UPDATE OR DELETE ON public."{name}" '
        "FOR EACH STATEMENT EXECUTE FUNCTION public.rest_gauntlet_refuse();"
        for name in tables(copy)
        if name not in open_tables
    )
    return (
        "CREATE FUNCTION public.rest_gauntlet_refuse() RETURNS trigger LANGUAGE plpgsql AS "
        "$$ BEGIN RAISE EXCEPTION 'this copy is sealed'; END $$;\n" + "\n".join(triggers)
    )
