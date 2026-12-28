"""Builds, resets and checks the pinned InvenTree fixture. See README.md in this folder."""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

from rest_gauntlet.contracts import ALLOWED_PATHS

HERE = Path(__file__).parent
LOCK = HERE / "lock.json"
# Outside the repository, because it holds credentials and must outlive any one worktree.
HOME = Path(
    os.environ.get("REST_GAUNTLET_FIXTURE_HOME", Path.home() / ".rest-gauntlet" / "fixture")
)
# Separate files, so that a process serving an agent never has to read a database password.
API_SECRETS = HOME / "api.json"
DATABASE_SECRETS = HOME / "database.json"
SNAPSHOT = HOME / "snapshot" / "inventree.dump"

API_PORT = 8608
SQL_PORT = 55432
ORIGIN = f"http://127.0.0.1:{API_PORT}"
API_VERSION = 608
# Detail paths that take a part, because their own collection has no key or does not exist.
PART_KEYED = {"/api/part/thumbs/": "/api/part/", "/api/pricing/part/": "/api/part/"}
# These check the body before the user's permission on the record it names, or have no such check.
# An empty body fails with a 400, which does not show that a complete one would be refused. The
# gateway sends only GET, so no run can reach them.
VALIDATED_FIRST = {
    ("POST", "/api/attachment/"),
    ("DELETE", "/api/attachment/"),
    ("DELETE", "/api/data-output/"),
    ("DELETE", "/api/importer/row/"),
    ("POST", "/api/importer/session/"),
    ("DELETE", "/api/importer/session/"),
    ("POST", "/api/note/"),
    ("PUT", "/api/note/{id}/"),
    ("POST", "/api/note/image/"),
    ("DELETE", "/api/notifications/"),
    ("POST", "/api/parameter/"),
    ("DELETE", "/api/parameter/"),
    ("PUT", "/api/parameter/{id}/"),
}
POSTGRES = "postgres:17@sha256:0027bef26712baaee437a4ea48fdf3d2d2e2bc5f0d81615374408ca320f3c7e3"
SOURCES = {
    "inventree": (
        "https://github.com/inventree/InvenTree.git",
        "0c74e31486ebc4b6429a5ee466e9d098acf85441",
    ),
    "demo-dataset": (
        "https://github.com/inventree/demo-dataset.git",
        "d3f0a9b4c1b02d55db5f5d3e16fa3f228454d5ed",
    ),
}
IMAGE_TAG = "rest-gauntlet/inventree:0c74e31"

# Rows here change when the server starts or a token is used, so they are not hashed.
VOLATILE = {
    "django_q_ormq",
    "django_q_schedule",
    "django_q_task",
    "django_session",
    "django_site",
    "error_report_error",
    "users_apitoken",
}
# InvenTree's own bookkeeping, such as plugin lock times, has keys starting with an underscore.
ROW_FILTERS = {"common_inventreesetting": r"WHERE key NOT LIKE '\_%'"}
# These hold password hashes, import times or generated row IDs, so they differ in each import.
PER_IMPORT = {
    "auth_group_permissions",
    "auth_user",
    "auth_user_groups",
    "common_inventreesetting",
    "django_migrations",
    "users_userprofile",
}
# Credentials. The SQL user cannot read these.
PRIVATE_PREFIXES = ("account_", "auth_user", "django_session", "mfa_", "oauth2_", "socialaccount_")
PRIVATE = {"users_apitoken", "usersessions_usersession"}


def run(*command: str | Path, stdin: str | None = None, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        [str(part) for part in command],
        input=stdin,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    if done.returncode:
        sys.exit(f"{done.stdout[-3000:]}\nFailed: {command[0]} {command[1]}")
    return done.stdout


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        sys.exit(f"{path} is missing. Run the build and import commands first.")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def compose(*args: str, stdin: str | None = None) -> str:
    keys = read_json(DATABASE_SECRETS)
    env = os.environ | {
        "INVENTREE_IMAGE": read_json(LOCK)["image"]["id"],
        "POSTGRES_IMAGE": POSTGRES,
        "API_ORIGIN": ORIGIN,
        "API_PORT": str(API_PORT),
        "SQL_PORT": str(SQL_PORT),
        "DB_PASSWORD": keys["db_password"],
        "SECRET_KEY": keys["secret_key"],
        "SNAPSHOT_DIR": SNAPSHOT.parent.as_posix(),
        "DATASET_DIR": (HOME / "src" / "demo-dataset").as_posix(),
    }
    return run("docker", "compose", "-f", HERE / "compose.yaml", *args, stdin=stdin, env=env)


def psql(sql: str, database: str = "inventree") -> str:
    # Standard input, because the hash query is too long for a Windows command line.
    options = ("-X", "-A", "-t", "-q", "-v", "ON_ERROR_STOP=1")
    return compose(
        "exec", "-T", "db", "psql", *options, "-U", "inventree", "-d", database, stdin=sql
    )


def fetch(name: str) -> Path:
    url, commit = SOURCES[name]
    folder = HOME / "src" / name
    if not (folder / ".git").exists():
        folder.mkdir(parents=True, exist_ok=True)
        run("git", "init", "-q", folder)
        # Windows line endings would break the image's shell scripts and change the hashes.
        run("git", "-C", folder, "config", "core.autocrlf", "false")
        run("git", "-C", folder, "fetch", "-q", "--depth", "1", url, commit)
        run("git", "-C", folder, "checkout", "-q", "FETCH_HEAD")
    if run("git", "-C", folder, "rev-parse", "HEAD").strip() != commit:
        sys.exit(f"{folder} is not at {commit}")
    if run("git", "-C", folder, "status", "--porcelain").strip():
        sys.exit(f"{folder} has local changes")
    return folder


def build() -> None:
    source = fetch("inventree")
    short = SOURCES["inventree"][1][:7]
    run(
        *("docker", "build", "--target", "production", "-t", IMAGE_TAG),
        *("--build-arg", f"commit_hash={short}", "--build-arg", "commit_date=2026-12-24"),
        *("-f", source / "contrib/container/Dockerfile", source),
    )
    image = run("docker", "image", "inspect", IMAGE_TAG, "--format", "{{.Id}}").strip()
    # A second build would differ, because the Dockerfile installs unpinned system packages.
    archive = HOME / "image.tar"
    run("docker", "save", "-o", archive, IMAGE_TAG)
    lock = read_json(LOCK) if LOCK.exists() else {}
    lock["image"] = {"id": image, "archive_sha256": sha256(archive)}
    write_json(LOCK, lock)
    print(f"built {image}")


def tables() -> list[str]:
    names = psql("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    return names.split()


def table_hashes(include_volatile: bool = False) -> dict[str, str]:
    """Row count and content hash of each table, whatever order the rows are stored in."""
    names = [name for name in tables() if include_volatile or name not in VOLATILE]
    selects = (
        f"SELECT '{name}', count(*), encode(sha256(convert_to(coalesce(string_agg("
        f"t::text, E'\\n' ORDER BY t::text COLLATE \"C\"), ''), 'UTF8')), 'hex') "
        f'FROM public."{name}" t {ROW_FILTERS.get(name, "")}'
        for name in names
    )
    rows = psql("SET TIME ZONE 'UTC';\n" + "\nUNION ALL\n".join(selects)).splitlines()
    return {name: f"{count} {digest}" for name, count, digest in (row.split("|") for row in rows)}


def combined(hashes: dict[str, str]) -> str:
    lines = "".join(f"{name} {value}\n" for name, value in sorted(hashes.items()))
    return hashlib.sha256(lines.encode()).hexdigest()


def create_database() -> None:
    """An empty database, plus the SQL user. Roles live outside the dump."""
    password = read_json(DATABASE_SECRETS)["sql_password"]
    psql(
        f"""
        DROP DATABASE IF EXISTS inventree WITH (FORCE);
        CREATE DATABASE inventree;
        SELECT 'CREATE ROLE gauntlet_sql LOGIN' WHERE NOT EXISTS
            (SELECT FROM pg_roles WHERE rolname = 'gauntlet_sql') \\gexec
        ALTER ROLE gauntlet_sql PASSWORD '{password}';
        ALTER ROLE gauntlet_sql SET default_transaction_read_only = on;
        ALTER ROLE gauntlet_sql SET timezone = 'UTC';
        REVOKE ALL ON DATABASE inventree FROM PUBLIC;
        GRANT CONNECT ON DATABASE inventree TO gauntlet_sql;
        """,
        database="postgres",
    )


def grant_sql_access() -> None:
    allowed = [
        f'public."{name}"'
        for name in tables()
        if name not in PRIVATE and not name.startswith(PRIVATE_PREFIXES)
    ]
    psql(f"GRANT SELECT ON {', '.join(allowed)} TO gauntlet_sql;")
    # API responses show who created an order, so expected answers may need user names.
    psql("GRANT SELECT (id, username, first_name, last_name) ON auth_user TO gauntlet_sql;")


def import_dataset(replace: bool) -> None:
    if SNAPSHOT.exists() and not replace:
        sys.exit(f"{SNAPSHOT} exists. Pass --replace to make a new snapshot.")
    dataset = fetch("demo-dataset")
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    keys = {name: secrets.token_urlsafe(36) for name in ("db_password", "sql_password")}
    keys["secret_key"] = secrets.token_urlsafe(48)
    if DATABASE_SECRETS.exists():
        compose("--profile", "import", "down", "--volumes")
    write_json(DATABASE_SECRETS, keys)

    compose("up", "-d", "--wait", "db")
    create_database()
    log = compose(
        *("run", "--rm", "-T", "importer", "bash", "-c"),
        "cp -r /dataset/media/. data/media/ && invoke import-records"
        # Not --bulk, which fails on two settings rows that InvenTree adds at first start.
        " --ignore-nonexistent --clear --filename /dataset/inventree_data.json",
    )
    (HOME / "import.log").write_text(log, encoding="utf-8")
    output = compose(
        *("run", "--rm", "-T", "importer", "bash", "-c"),
        "cd src/backend/InvenTree && python manage.py shell",
        stdin=(HERE / "create_reader.py").read_text(encoding="utf-8"),
    )
    token = next(line for line in output.splitlines() if line.startswith("TOKEN="))
    write_json(API_SECRETS, {"api_token": token.removeprefix("TOKEN=").strip()})
    settle()
    grant_sql_access()
    compose(
        *("exec", "-T", "db", "pg_dump", "-U", "inventree", "-Fc"),
        *("-f", f"/snapshot/{SNAPSHOT.name}", "inventree"),
    )

    hashes = table_hashes()
    lock = read_json(LOCK)
    lock |= {
        "api_version": API_VERSION,
        "imported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "time_zone": "UTC",
        "postgres_image": POSTGRES,
        "sources": {name: commit for name, (_, commit) in SOURCES.items()},
        "dataset_sha256": sha256(dataset / "inventree_data.json"),
        "snapshot_sha256": sha256(SNAPSHOT),
        "migrations": int(psql("SELECT count(*) FROM django_migrations")),
        "content_sha256": combined(hashes),
        "dataset_content_sha256": combined(
            {name: value for name, value in hashes.items() if name not in PER_IMPORT}
        ),
        "tables": hashes,
    }
    write_json(LOCK, lock)
    print(f"imported, content {lock['content_sha256']}")


def wait_for_server() -> None:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            if httpx2.get(f"{ORIGIN}/api/", timeout=5).status_code == 200:
                return
        except httpx2.TransportError:
            pass
        time.sleep(1)
    sys.exit("The server did not start. See: docker logs rest-gauntlet-fixture-server-1")


def settle() -> None:
    """Lets the first start do its one-time writes, so that later starts change nothing."""
    compose("up", "-d", "server")
    wait_for_server()
    compose("rm", "--stop", "--force", "server")
    # The first start also queues work and reports a plugin mismatch that it has just resolved.
    psql(
        "DELETE FROM django_q_ormq; DELETE FROM error_report_error;"
        "DELETE FROM common_notificationmessage; DELETE FROM common_notificationentry;"
    )


def reset() -> None:
    if sha256(SNAPSHOT) != read_json(LOCK)["snapshot_sha256"]:
        sys.exit(f"{SNAPSHOT} is not the snapshot recorded in lock.json")
    compose("up", "-d", "--wait", "db")
    compose("rm", "--stop", "--force", "server")
    create_database()
    compose(
        *("exec", "-T", "db", "pg_restore", "-U", "inventree", "-d", "inventree"),
        *("--exit-on-error", "--jobs", "2", f"/snapshot/{SNAPSHOT.name}"),
    )
    psql("ANALYZE")
    compose("up", "-d", "server")
    wait_for_server()
    check_content()


def check_content() -> None:
    expected = read_json(LOCK)["tables"]
    actual = table_hashes()
    changed = sorted(name for name in expected | actual if expected.get(name) != actual.get(name))
    if changed:
        sys.exit(f"Data differs from lock.json in: {', '.join(changed)}")
    print(f"content {combined(actual)} matches lock.json")


def client() -> httpx2.Client:
    token = read_json(API_SECRETS)["api_token"]
    return httpx2.Client(base_url=ORIGIN, headers={"Authorization": f"Token {token}"}, timeout=60)


def operations(schema: dict[str, Any]) -> Iterable[tuple[str, str]]:
    for path, methods in schema["paths"].items():
        if path in ALLOWED_PATHS:
            for method in methods:
                if method in {"get", "post", "put", "patch", "delete"}:
                    yield method.upper(), path


class Samples:
    """Real records to put in the paths, so that a refusal is not just a 404."""

    def __init__(self, api: httpx2.Client) -> None:
        self.api = api
        self.rows: dict[str, dict[str, Any] | None] = {}

    def first(self, collection: str) -> dict[str, Any] | None:
        if collection not in self.rows:
            body = self.api.get(collection, params={"limit": 1}).raise_for_status().json()
            rows = body["results"] if isinstance(body, dict) else body
            self.rows[collection] = rows[0] if rows else None
        return self.rows[collection]

    def fill(self, path: str) -> tuple[str, bool]:
        """The path with its placeholders filled in, and whether the record exists."""
        found = True
        while "{" in path:
            collection, _, rest = path.partition("{")
            name, _, rest = rest.partition("}")
            if name == "statusmodel":
                value: Any = "StockStatus"
            else:
                row = self.first(PART_KEYED.get(collection, collection))
                found = found and row is not None
                row = row or {"pk": 1}
                value = row["key"] if name in {"key", "plugin"} else row.get("pk", row.get("id"))
            path = f"{collection}{value}{rest}"
        return path, found


def verify(*, writes: bool = True) -> None:
    """Checks the running server. Sends real write requests, which must all be refused."""
    problems: list[str] = []
    with client() as api:
        version = api.get("/api/").json()["apiVersion"]
        if version != API_VERSION:
            problems.append(f"server reports API {version}")
        if api.get("/api/part/", params={"limit": 1}, headers={"Authorization": ""}).is_success:
            problems.append("data is readable without a token")

        page = api.get("/api/part/", params={"limit": 1}).json()
        if not page["next"].startswith(f"{ORIGIN}/api/part/"):
            problems.append(f"the next page is on another origin: {page['next']}")

        schema = api.get("/api/schema/", headers={"Accept": "application/json"}).json()
        calls = [call for call in operations(schema) if writes or call[0] == "GET"]
        missing = set(ALLOWED_PATHS) - {path for method, path in calls if method == "GET"}
        problems += [f"the server has no GET {path}" for path in sorted(missing)]
        samples = Samples(api)
        urls = {path: samples.fill(path) for _, path in calls}
        about = {"model_type": "part", "model_id": (samples.first("/api/part/") or {})["pk"]}

        def send(call: tuple[str, str]) -> tuple[str, str, int]:
            method, path = call
            params = None
            if method == "GET" and "{" not in path:
                # More than one row, because reading can write for some records and not others.
                params = about if path == "/api/instance-info/" else {"limit": 100}
            body: dict[str, str] | None = None if method == "GET" else {}
            done = api.request(method, urls[path][0], params=params, json=body)
            return method, path, done.status_code

        # GETs run first, so that a write that got through cannot affect them.
        with ThreadPoolExecutor(4) as pool:
            reads = list(pool.map(send, [call for call in calls if call[0] == "GET"]))
            refused = list(pool.map(send, [call for call in calls if call[0] != "GET"]))
    empty = sorted(path for path, (_, found) in urls.items() if not found)
    problems += [
        f"{m} {path} returned {status}"
        for m, path, status in reads
        if status != (404 if path in empty else 200)
    ]
    unproven = [
        f"{m} {path}"
        for m, path, status in refused
        if (status == 404 and path in empty) or (status == 400 and (m, path) in VALIDATED_FIRST)
    ]
    problems += [
        f"{m} {path} returned {status}"
        for m, path, status in refused
        if status not in {403, 405} and f"{m} {path}" not in unproven
    ]
    print(f"API {version}: {len(reads)} GET operations, {len(refused)} write operations")
    print(f"no record to read, so 404 is expected: {', '.join(empty)}")
    if unproven:
        print(f"answered 404 or 400, so not proven to be refused: {', '.join(unproven)}")

    problems += check_sql_user()
    if problems:
        print("\n".join(problems))
    check_content()
    if problems:
        sys.exit(1)
    print("all checks passed")


def check_sql_user() -> list[str]:
    """Connects as the SQL user and tries what it must and must not be able to do."""
    password = read_json(DATABASE_SECRETS)["sql_password"]
    allowed = {
        "SELECT count(*) FROM part_part": True,
        "SELECT count(*) FROM stock_stockitem": True,
        "SELECT username FROM auth_user": True,
    }
    refused = {
        # Turning read-only mode off must not help, because the role has no write grants.
        "SET default_transaction_read_only = off; DELETE FROM part_partstar": False,
        "SET default_transaction_read_only = off; CREATE TABLE public.x (y int)": False,
        "SELECT key FROM users_apitoken": False,
        "SELECT password FROM auth_user": False,
    }
    problems = []
    for sql, expected in (allowed | refused).items():
        done = compose(
            *("exec", "-T", "-e", f"PGPASSWORD={password}", "db", "sh", "-c"),
            'psql -X -At -v ON_ERROR_STOP=1 -h 127.0.0.1 -U gauntlet_sql -d inventree -c "$0"'
            " >/dev/null 2>&1 && echo yes || echo no",
            sql,
        )
        if (done.strip() == "yes") != expected:
            problems.append(f"SQL user: unexpected result for: {sql}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="build the InvenTree image from the pinned commit")
    importer = commands.add_parser("import", help="import the dataset and save the snapshot")
    importer.add_argument("--replace", action="store_true", help="discard the current snapshot")
    commands.add_parser("reset", help="restore the snapshot and start the server")
    commands.add_parser("check", help="compare the data with lock.json")
    verifier = commands.add_parser(
        "verify", help="check version, access and refused writes, then the data"
    )
    verifier.add_argument("--reads-only", action="store_true", help="send no write requests")
    commands.add_parser("stop", help="stop the containers and keep the data")
    args = parser.parse_args()
    if shutil.which("docker") is None:
        sys.exit("Docker is not on PATH")
    match args.command:
        case "build":
            build()
        case "import":
            import_dataset(args.replace)
        case "reset":
            reset()
        case "check":
            check_content()
        case "verify":
            verify(writes=not args.reads_only)
        case "stop":
            compose("stop")


if __name__ == "__main__":
    main()
