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

The Worker serves MCP with the SDK's own stateless transport. Cloudflare's guide uses
`createLegacyMcpHandler` from `agents`, but that needs a package we have not pinned, so `agents` is
no longer used. The two tools are the same either way.

## Rules it applies

| Topic | Rule |
|---|---|
| Instructions | Only the shared opening sentence. Cloudflare's tool descriptions explain the rest. |
| Our text in the `execute` description | What `codemode.request()` returns, and that only GET is allowed. |
| Result of a request | `{ status, body }`, like the shared GET tool. `body` is parsed JSON. |
| Truncated response | `truncated` is true and `body` is the text that was kept, which will not parse as JSON. |
| Denied, failed or malformed request | Throws inside the script, which may catch it. |
| A run limit runs out | The run ends at once, even if the script catches the error. |
| Script time | Cloudflare's default of 60 s. This cannot stop code that never yields, such as `for (;;) {}`. That lasts until the run's 180 s limit. |
| Sandbox memory | 128 MB, Cloudflare's own limit. |

## To review in the pilot

- **The shared cap applies to every response a script reads.** Outside this benchmark, Code Mode
  scripts can read whole pages and return a summary, which is much of its appeal. Here a script gets
  about 16 stock items per request, as the other strategies do. It can still make many requests in
  one tool call. Say this in the article.
- **Code Mode has a second cap of its own.** It cuts what the script returns to the model at 24,000
  characters, and marks the cut with `--- TRUNCATED ---` in the stored tool result. It is fixed in
  the package. It equals `response_chars` today, so changing that limit would make them differ.

## Checked

- `tests/test_code_mode.py` runs the real Worker, gateway and run loop over the stub API. Every way
  tried to open a connection from generated code fails, and a listener on this computer sees none.
  One script can use all 100 API requests at once.
- One paid run on 28 December 2026 answered `smoke-ipn` correctly against the fixture, with DeepSeek
  V4.1 Flash through OpenRouter: 3 model requests, 2 tool calls, 1 API request and $0.0009.
