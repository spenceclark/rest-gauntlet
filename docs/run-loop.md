# Run loop

Phase 4, in `src/rest_gauntlet/runner/`. `BenchmarkRunLoop` runs one attempt, and `execute` works
through a schedule of them.

## Rules it applies

| Topic | Rule |
|---|---|
| Time limit | Starts just before the first model request. Opening a strategy is outside it, with its own 60 s limit. |
| Model requests | Every attempt counts, including retries and the format repair. |
| Tool calls | Every call the model issues counts, including failed calls and unknown tools. A batch that passes the limit ends the run before any of it runs. |
| Provider retry | One per run, for a 429 or 5xx, or an error OpenRouter puts inside a 200. It waits as long as the provider's `Retry-After` asks, or 20 s without one. **The wait stops the run's clock**, so it is not part of the 240 s or of the reported time. The gap between two usage records shows it, and the report gives its total. Exhausted quota, or a requested wait over 60 s, is not retried. |
| Lost connection | One more retry per run, apart from the provider retry. It covers `httpx2.NetworkError` (such as the TLS errors in the pilots) and `RemoteProtocolError`. It waits 1 s, which counts as run time. Time-outs are not retried. With no model request left, the run is an outage. |
| Format repair | One per run. An empty reply counts as a format error. |
| Outages | 429, 5xx, lost connections, bad keys and harness faults are `infrastructure_error`. A request the provider rejects as invalid, such as one over the context limit, is `model_error`. An error while closing the strategy never changes how a run ended. |

## Provider settings

`ModelConfig.settings` holds Pydantic AI model settings. `max_tokens` is required, at most 20,000.
Settings that could switch model or upstream, retry unseen, drop context or share state between
runs are refused. OpenRouter requests use only the pinned upstream, with fallbacks and context
compression off.

Prompt caching is on by default. Claude gets 5-minute markers on the instructions and the latest
message. GPT gets a marker on the instructions, plus OpenAI's automatic one. Qwen gets the same
markers as Claude, because Alibaba only caches where one is set. OpenRouter says Alibaba's dated
snapshot models do not support this. For those, set `openrouter_cache_instructions` and
`openrouter_cache_messages` to `false`.

Addresses are fixed in code, so `ANTHROPIC_BASE_URL` and similar variables have no effect.

## Cost

`UsageRecord.native` keeps the provider's usage fields, and `map_usage` derives the shared counts.
`config/prices.toml` is a dated snapshot of rates. `estimated_cost` and `uncached_equivalent` return
`None` if a count they need is unknown.

## Files

One directory per schedule:

| File | Contents |
|---|---|
| `manifest.json` | Seed, run order and the inputs that must not change on resume |
| `records.jsonl` | One `RunRecord` per line, in the order runs finished |
| `spend.jsonl` | Two lines per model request: the reservation, then the settled cost |

A run is done once its record is written, so a wrong answer is never run again. If the process
dies, runs in progress have no record and run again, but their cost stays in `spend.jsonl`.
Before the first run, `execute` checks every model's settings, key and price. It stops when one
model's provider fails or rejects five runs in a row. Outages run again only with `replace_outages=True`, and the new record has
the same key and names the one it replaces, so grade the latest.

## Spend ceiling

Before each request, its worst possible cost is reserved: one token per byte of input at the
dearest input rate, plus `max_tokens` of output. A request that could pass the ceiling is not sent,
and the schedule stops. If the provider leaves out a token count, the
measured tokens are charged at the dearest rate. With no usage at all, the reservation stands. The schedule can
therefore stop a little early, but not late. The interrupted runs are recorded as outages.

A request that lost its connection may have been billed, so its reservation stands, whether or not the
retry works. Each failed request keeps its own usage record, with `HTTP 503: …` for a provider error and
`ReadError: …` or similar for a lost connection. The analysis report counts the two kinds of retry separately.

## Checked against live providers

OpenRouter's responses for DeepSeek and Qwen were compared on 28 December 2026: see
[benchmark.md](benchmark.md). The Claude and GPT tests still replay responses written from the
providers' public documentation. Compare those with real ones when the tier is chosen.
