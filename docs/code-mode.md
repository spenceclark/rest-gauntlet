# Strategy F: Code Mode

Phase 6F. The model writes JavaScript for two tools, `search` and `execute`, which come from
Cloudflare's `openApiMcpServer`. The adapter is `src/rest_gauntlet/strategies/code_mode.py`, and the
Worker is in `worker/`.

## Build it

```
cd worker
npm ci
npm run build
```

Rebuild after a change to `worker/src/`, `wrangler.jsonc` or the lock file. A run refuses to start
with a missing or outdated build. If the build cannot find `@cloudflare/workerd-…`, run `npm ci`
again: npm can skip that download without an error.

## How a request travels

1. Pydantic AI calls the Worker over MCP, on this computer only.
2. The Worker runs the model's code in a sandbox that has no network access and no credentials.
3. `codemode.request()` in that code goes back to the Worker, then to a small server in our process.
4. That server calls `ApiGateway.request`, so scope, limits, events and the response cap are the
   shared ones.

The Worker runs in `workerd`, Cloudflare's runtime, without `wrangler dev`. Each run starts its own
process, which takes about 0.6 s outside the run's time limit, and stops it at the end.

## What is Cloudflare's and what is ours

The article has to disclose this. Versions are pinned in `worker/package-lock.json`.

| Piece | Status | Detail |
|---|---|---|
| `openApiMcpServer` from `@cloudflare/codemode` | Used unchanged | Defines both tools and their descriptions, resolves `$ref`s in the spec, and cuts long script results |
| Notice after a script that read shortened responses | Ours | Added to the tool result, outside Cloudflare's package |
| `DynamicWorkerExecutor` from `@cloudflare/codemode` | Used unchanged | Runs the code, with its default 60 s timeout and network block |
| Worker Loader and `workerd` | Used, on this computer | Cloudflare's sandbox and runtime. We set the 128 MB memory limit |
| `request` callback and `description` text | Ours, as the package intends | The callback calls the shared gateway, so every strategy has the same limits. The text says what a request returns |
| `createLegacyMcpHandler` from `agents` | Replaced | Cloudflare's guide uses it to serve MCP. It needs a package we have not pinned, so the Worker uses the MCP SDK's stateless transport. The tools and their text are the same either way |
| `wrangler dev` or a deployed Worker | Replaced | `wrangler` only bundles the Worker. We run `workerd` directly, with one process per run, so a stuck script cannot affect another run. Nothing runs on Cloudflare's network, so its CPU limits do not apply |
| Whole API responses inside scripts | Restricted | The shared response cap applies first. See the pilot notes below |

## Rules it applies

| Topic | Rule |
|---|---|
| Instructions | Only the shared opening sentence. Cloudflare's tool descriptions explain the rest. |
| Our text in the `execute` description | What `codemode.request()` returns, and that only GET is allowed. |
| Result of a request | `{ status, body }`, like the shared GET tool. `body` is parsed JSON. |
| Shortened response | `truncated` is true and `body` is parsed JSON with some items missing. See [integration.md](integration.md). |
| A script read a shortened response | Our Worker adds a second text item to the tool result, saying so. |
| Denied, failed or malformed request | Throws inside the script, which may catch it. |
| A run limit runs out | The run ends at once, even if the script catches the error. |
| Script time | Cloudflare's default of 60 s. This cannot stop code that never yields, such as `for (;;) {}`. That lasts until the run's 180 s limit. |
| Sandbox memory | 128 MB, Cloudflare's own limit. |

## To review in the pilot

- **The shared cap applies to every response a script reads.** Outside this benchmark, Code Mode
  scripts can read whole pages and return a summary, which is much of its appeal. Here a script gets
  about 16 stock items per request, as the other strategies do. It can still make many requests in
  one tool call. Say this in the article.
- **A script can use a shortened response without noticing.** It might add up the 16 items it got. The
  other strategies' models read the notice in the response itself. Here only the script does, so the
  Worker adds a notice to the tool result.
- **Code Mode has a second cap of its own.** It cuts what the script returns to the model at 24,000
  characters, and marks the cut with `--- TRUNCATED ---` in the stored tool result. It is fixed in
  the package. It equals `response_chars` today, so changing that limit would make them differ.

## Checked

- `tests/test_code_mode.py` runs the real Worker, gateway and run loop over the stub API. Every way
  tried to open a connection from generated code fails, and a listener on this computer sees none.
  One script can use all 100 API requests at once.
- One paid run on 28 December 2026 answered `smoke-ipn` correctly against the fixture, with DeepSeek
  V4.1 Flash through OpenRouter: 3 model requests, 2 tool calls, 1 API request and $0.0009.
