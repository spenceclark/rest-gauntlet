# Contracts

These types let Phases 1 to 5 proceed in separate threads. They are in
`src/rest_gauntlet/contracts/` and were frozen at gate G1 on 28 December 2026. Changing one now
needs Spencer's agreement, because every later phase builds on them.

## Who builds what

| Phase | Implements | Uses | Suggested location |
|---|---|---|---|
| 1. Fixture | A running server at a known origin | none | `fixture/` |
| 2. Reduced spec | `ReducedSpec`, `Operation` | none | `src/rest_gauntlet/spec/` |
| 3. Gateway | `ApiGateway`, `GatewayFactory` | `Limits`, `stub_api_transport()` | `src/rest_gauntlet/gateway/` |
| 4. Run loop | `RunLoop` | everything, with `StubGateway` and `scripted_model()` | `src/rest_gauntlet/runner/` |
| 5. Cases and evaluators | Loading and scoring | `Case`, `CaseKey`, `RunRecord`, `parse_answer()` | `src/rest_gauntlet/evaluation/` |

Each track adds its own package and does not edit another track's. Phase 4 does not extend
`StubRunLoop`; that exists to prove the contracts fit together.

## Rules the types do not show

**Gateway**
- `ALLOWED_PATHS` is the one definition of the scope, and `in_scope()` matches a real path against it.
  The gateway, the reduced spec and the case checks all use it.
- `get` returns every HTTP response, including 4xx and 5xx.
- It raises `RequestDenied` or `TargetRequestFailed` when the agent may carry on. Adapters turn
  these into a tool error.
- It raises `BudgetExceeded` when a per-run limit is gone. Adapters must let it through.
- It logs a `GatewayEvent` for every request sent and every denied attempt. Denied attempts do not
  use up the request limit. Calls refused or cancelled before dispatch because a limit ran out log
  no event; the run record names the limit.
- `request` is `get` for adapters whose caller chooses the method, such as strategy F. It denies
  and logs anything but GET.
- A query with an `export` parameter is denied, because InvenTree writes to its database for one.

**Strategies**
- `StrategyBundle.instructions` must be byte-identical across runs, or prompt caching fails.
- Strategies A to D use `strategies/get_tool.py`, so the tool cannot differ between them.

**Answers**
- `parse_answer` checks syntax and types, not correctness. A `FormatError` message never contains
  the expected answer, so it can be sent back for the one format repair.
- Decimals and money are kept as strings. Never convert them to `float`.
- Every question shows the same abstention options.
- The abstention reasons are final. Every question gives the same one-line meaning for each, and
  [cases.md](cases.md) has the rules for authors.

**Private data**
- `CaseKey` holds expected answers and SQL. Never load it in a process that serves an agent.
- Sealed cases stay outside this repository until the runs finish. They are now in [cases/sealed](../cases/sealed/README.md).

**Usage**
- Unknown values are `None`, never 0.
- The five input counts do not overlap. `reasoning_tokens` is part of `output_tokens`.

**Run records**
- Every ending produces a `RunRecord`, including failures.
- `RunKey` identifies a scheduled attempt. `record_id` identifies one execution of it, so a
  replacement for an outage has the same key and a new ID.

## Libraries

FastMCP 4 and the current model SDKs use `httpx2`, so use that and not `httpx`. All versions are
pinned exactly in `pyproject.toml`, `uv.lock` and `worker/package-lock.json`.
Strategy F's Worker serves MCP through `@modelcontextprotocol/sdk` 1.32.2. The `agents` package is
still in `worker/package.json` and also requires that exact version, but the Worker does not use it.
