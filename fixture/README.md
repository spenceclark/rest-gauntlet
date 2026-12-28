# InvenTree fixture

A local InvenTree server with a fixed database, at API 608. Everything is pinned in
[lock.json](lock.json): source commits, image, database image, snapshot and a hash for each table.

| | |
|---|---|
| API | `http://127.0.0.1:8608`, header `Authorization: Token <api_token>` |
| SQL | `127.0.0.1:55432`, database `inventree`, user `gauntlet_sql` |
| Credentials | `~/.rest-gauntlet/fixture/secrets.json`, as `api_token` and `sql_password` |
| Time zone | UTC |

The credentials, source checkouts, image archive and snapshot are in `~/.rest-gauntlet/fixture`,
outside the repository. Set `REST_GAUNTLET_FIXTURE_HOME` to move them.

## Commands

Run these from the repository root, each as `uv run python fixture/fixture.py <command>`.

| Command | What it does |
|---|---|
| `build` | Builds the image from the pinned commit and saves an archive of it |
| `import` | Imports the dataset, creates both users and saves the snapshot. Rewrites `lock.json` |
| `reset` | Restores the snapshot, starts the server and compares every hashed table with `lock.json` |
| `check` | Compares the data with `lock.json` without restoring |
| `verify` | Calls every operation in scope, reads and writes, and tests the SQL user |
| `stop` | Stops the containers and keeps the data |

For normal use, run `reset`. `build` and `import` are for a new computer. `import` refuses to
replace a snapshot unless you pass `--replace`.

A new build has a different image ID, because InvenTree's Dockerfile installs unpinned system
packages. To use the same image elsewhere, run `docker load -i image.tar`.

## Settings that differ from a normal install

- **No background worker.** Scheduled work such as exchange-rate updates is queued at startup but
  never runs. External names do not resolve inside the server either.
- **No request throttle.** InvenTree allows 60 requests a second per user by default, which would
  return 429s when benchmark runs overlap.
- **Read-only media.** The server cannot change uploaded files.
- **Two server processes with four threads each**, and no Redis cache.

## What is not hashed

A few tables change whenever the server starts or a token is first used on a new day: the task
queue, sessions, API tokens, site name, error log and global settings. They are listed as
`VOLATILE` in `fixture.py`. Do not write a case that depends on them.
