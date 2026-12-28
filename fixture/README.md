# InvenTree fixture

A local InvenTree server with a fixed database, at API 608. Everything is pinned in
[lock.json](lock.json): source commits, image, database image, snapshot and a hash for each table.

| | |
|---|---|
| API | `http://127.0.0.1:8608`, header `Authorization: Token <api_token>` |
| SQL | `127.0.0.1:55432`, database `inventree`, user `gauntlet_sql` |
| API token | `api_token` in `~/.rest-gauntlet/fixture/api.json` |
| SQL password | `sql_password` in `~/.rest-gauntlet/fixture/database.json`. Never load this in a process that serves an agent |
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
| `verify` | Calls every endpoint in scope, reads and writes, and tests the SQL user. `--reads-only` sends no write requests |
| `stop` | Stops the containers and keeps the data |

For normal use, run `reset`.

**To move to another computer**, copy the whole `~/.rest-gauntlet/fixture` folder, run
`docker load -i image.tar`, then `reset`. Uploaded files are not included, but the API token
cannot open image links in any case. Keep a backup of the folder, because a rebuild cannot reproduce it exactly.

**To rebuild from scratch**, run `build` and `import`. `import` refuses to replace a snapshot
unless you pass `--replace`. Both rewrite `lock.json`:

- The image ID changes, because InvenTree's Dockerfile installs unpinned system packages.
- `content_sha256` changes, because password hashes and migration times are new.
- `dataset_content_sha256` should not change. It leaves those tables out, so use it to show that a
  rebuilt fixture holds the same data.

Use `127.0.0.1`, not `localhost`, which the server refuses with a 400.

## Settings that differ from a normal install

- **No background worker.** Scheduled work such as exchange-rate updates is queued at startup but
  never runs. External names do not resolve inside the server either.
- **No request throttle.** InvenTree allows 60 requests a second per user by default, which would
  return 429s when benchmark runs overlap.
- **Read-only media.** The server cannot change uploaded files.
- **Two server processes with four threads each**, and no Redis cache.

## What is not hashed

A few tables change whenever the server starts or a token is first used on a new day: the task
queue, sessions, API tokens, site name and error log, plus InvenTree's own rows in the settings
table. They are listed in `fixture.py`. Do not write a case that depends on them.
