# REST Gauntlet

Do you need to write an MCP server before an AI agent can use your REST API? This benchmark compares six
ways to connect an agent to an existing API, with no tool written for any business question. Seven models
answered 40 questions about [InvenTree](https://inventree.org), an open-source inventory system, through
150 of its read endpoints.

- **Results:** [the full report](docs/benchmark-report.md)
- **Article:** [Before You Write That MCP Server](https://spencerclark.dev/blog/before-you-write-that-mcp-server/)

| | Strategy | What the model gets |
|---|---|---|
| A | Whole spec | The reduced OpenAPI document in the prompt, and one GET tool |
| B | Search | Tools to search the specification, and the same GET tool |
| C | Search and skill | B, plus a skill with 48 facts about the API |
| D | Search and annotations | B, with the same facts attached to the specification |
| E | Generated tools | 150 tools, one for each operation, made by FastMCP |
| F | Code Mode | Cloudflare's `search` and `execute` tools, for writing JavaScript that calls the API |

F2, a variant of F whose scripts get whole API responses, was added after the results. So was a head-to-head
between A and F with InvenTree's whole API document, 677 operations, on an eighth model, GPT-6.3 Astra.

Claude built the harness and wrote the questions and the report, and Claude models are among those tested.
Section 11 of the report lists this and everything else to know before relying on the results.

## The questions

The 40 scored questions, their answers and SQL are in [cases/sealed](cases/sealed/README.md). They were sealed until the
runs had finished, and their hash was committed before the scored run, so you can check that they were not changed.
One answer was wrong and was corrected afterwards in a separate file. **They are now public, so later models may
have seen them in training.** Another 20 questions, used for development, are in `cases/dev` and `cases/dev-hard`.

## What is not here

| Missing | What that means for you |
|---|---|
| Raw run records, and the summaries that the report names as sources | You cannot recalculate the report's figures. `scripts/report_figures.py`, `scripts/compare_full_responses.py` and `scripts/compare_whole_spec.py` show how they were made |
| The fixture's database snapshot, server image and credentials | You build your own from the same pinned InvenTree commit and demo data. New credentials are made for you |

Paths under `~/.rest-gauntlet` in the documents are folders on the computer that ran the benchmark. The scored
run used the tag `scored-freeze`. The passes with Opus 5.6, GPT-6.2 Sol, F2 and GPT-6.3 Astra came later, and the report gives their commits.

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

## Run it yourself

This needs Docker and calls paid models. It has only been run on one Windows computer, and nobody has yet
rebuilt the fixture on a second one.

1. Build InvenTree and import its demo data. Both commands rewrite `fixture/lock.json`, because a rebuilt image and
   snapshot have new hashes. `dataset_content_sha256` should stay the same. See [fixture/README.md](fixture/README.md).

   ```
   uv run python fixture/fixture.py build
   uv run python fixture/fixture.py import
   uv run python fixture/fixture.py reset
   ```

2. Run the ten development questions with search and generated tools on one cheap model. `--ceiling` is a hard
   limit in US dollars. Prices in `config/prices.toml` were checked on 28 December 2026.

   ```
   uv run python -m rest_gauntlet.benchmark run runs/try --cases cases/dev/cases.yaml --strategies B,E --models deepseek-v4.1-flash --attempts 1 --seed 1 --ceiling 0.50
   ```

3. Grade the runs.

   ```
   uv run python -m rest_gauntlet.evaluation grade runs/try/records.jsonl --cases cases/dev/cases.yaml --keys cases/dev/keys.yaml --out runs/try-grades.jsonl
   ```

[docs/benchmark.md](docs/benchmark.md) explains stopping, resuming and spending, and [docs/analysis.md](docs/analysis.md)
makes the tables.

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
| `config/` | The shared run limits, the models and their prices |
| `cases/` | The scored and the development questions with their answers, and the hashes of the scored ones |
| `docs/` | The report, the [design](docs/rest-gauntlet-spec.md), the [build plan](docs/plan.md), the [analysis plan](docs/analysis-plan.md) and the pilot reviews |
| `third_party/` | InvenTree's published API schema |
| `fixture/` | The pinned InvenTree server and its reset script. See [fixture/README.md](fixture/README.md) |
| `worker/` | Strategy F's Cloudflare Worker. See [docs/code-mode.md](docs/code-mode.md) |
| `effort/log.csv` | Engineering effort. Add entries with `uv run rest-gauntlet effort --help` |

## Licence

The code and documents are under the [MIT licence](LICENSE).

InvenTree's work is also under the MIT licence, and keeps its own copyright notice:

- `third_party/inventree-schema/` is an unmodified copy of its API schema, with [its licence](third_party/inventree-schema/LICENSE).
- `src/rest_gauntlet/spec/data/` and `src/rest_gauntlet/strategies/data/` hold reduced or annotated versions of that schema,
  so the same notice applies to them.
- `src/rest_gauntlet/facts/data/facts.yaml` quotes short pieces of InvenTree's source, with the file each came from.
- The [demo data](https://github.com/inventree/demo-dataset) and the server are downloaded when you build the fixture, and
  are not in this repository. The development questions and their answers refer to records in that data.

This project is independent of InvenTree and of the makers of the models and tools it tests.
