# REST Gauntlet

A benchmark of six ways to give an agent an existing REST API. The design is in
[docs/rest-gauntlet-spec.md](docs/rest-gauntlet-spec.md) and the build order is in
[docs/plan.md](docs/plan.md).

## Set up

You need [uv](https://docs.astral.sh/uv/), Node 22 or later and Docker.

```
uv sync
npm --prefix worker ci && npm --prefix worker run build   # strategy F's Worker
uv run rest-gauntlet doctor     # checks tools and API keys
uv run rest-gauntlet fake-run   # one run with a stub API and stub model, at no cost
```

The keys `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` and `OPENROUTER_API_KEY` are read from the
operating system's environment variables. Do not put them in a file in this repository.

## Check a change

```
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
uv run pytest -m live   # needs the fixture. See docs/integration.md
```

## Where things are

| Path | Contents |
|---|---|
| `src/rest_gauntlet/contracts/` | Types and interfaces shared by every track. See [docs/contracts.md](docs/contracts.md) |
| `src/rest_gauntlet/stubs/` | Stand-in API, gateway, model, strategy and run loop for testing |
| `src/rest_gauntlet/strategies/` | Strategy adapters, plus the GET tool that A to D share |
| `config/limits.toml` | The shared run limits |
| `fixture/` | The pinned InvenTree server and its reset script. See [fixture/README.md](fixture/README.md) |
| `worker/` | Strategy F's Cloudflare Worker. See [docs/code-mode.md](docs/code-mode.md) |
| `effort/log.csv` | Engineering effort. Add entries with `uv run rest-gauntlet effort --help` |
