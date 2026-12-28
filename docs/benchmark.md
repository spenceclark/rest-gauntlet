# Running schedules

In `src/rest_gauntlet/benchmark/`. These commands turn the run loop into a pilot or a scored run.
They need the running fixture and the providers' API keys, and never load expected answers.

```
uv run python -m rest_gauntlet.benchmark preflight DIR --cases CASES --case ID --strategies A,B --models KEYS --ceiling USD
uv run python -m rest_gauntlet.benchmark run DIR --cases CASES --strategies A,B --models KEYS --attempts N --seed N --ceiling USD
uv run python -m rest_gauntlet.benchmark stop DIR
uv run python -m rest_gauntlet.benchmark forecast DIR... --also KEYS
```

Use one `DIR` for each schedule, outside any worktree, since it holds the only copy of paid
results. `~/.rest-gauntlet/runs/` is the usual place. Models are in `config/models.toml`.

## Starting, stopping and resuming

- **Resume** by giving the same `run` command again. It carries on with the runs that have no record.
- **It refuses to resume** if anything that affects results has changed: questions, schedule, limits,
  spec, fixture, concurrency, a model's settings or price, or the code. It names what changed. Code
  means `src/rest_gauntlet/`, `worker/` and `uv.lock`, without the reporting parts. Uncommitted
  changes count.
- **The ceiling** covers everything ever spent in `DIR`, and may be changed on resume. Runs that it
  stopped are recorded as outages.
- **`stop`** lets the runs in progress finish. Ctrl+C ends them at once. Those have no record, so
  they run again, and their cost still counts.
- **`--replace-outages`** reruns recorded outages and nothing else.

`starts.jsonl` in `DIR` records the commit, ceiling and result of each start. The other files are
described in [run-loop.md](run-loop.md).

## Preflight

It first compares each OpenRouter model with OpenRouter's public listing: the pinned upstream matches
exactly one endpoint, the prices match `config/prices.toml`, and tools, output and context are
enough for a full run. `--free` stops there. A problem stops it too, before anything is paid for.

Then each pair of model and strategy answers one easy question.

| Result | Meaning |
|---|---|
| `supported` | The provider took the prompt and tools, a tool ran, the answer parsed, and token counts and cost were as expected |
| `unsupported` | The provider refused the request. Report the pair, and do not work around it |
| `failed` | It ran, but something needs a look |
| `inconclusive` | An outage, or it did not run |

`responses.jsonl` keeps the raw responses, and `preflight.json` the results. An easy question does
not fill the context, so a full run's size is only checked against the listing.

### Results so far

28 December 2026, question `smoke-ipn`, one attempt each, $0.0081 in total. All eight answers were
also graded correct. Strategies C and D were not built yet. The upstreams' regions are not listed.

| Model | Strategy | Result | First request, input tokens | Requests | Cache reads | Cache writes | Cost |
|---|---|---|---:|---:|---:|---:|---:|
| deepseek-v4.1-flash | A | supported | 59,527 | 2 | 119,424 | 0 | $0.00038 |
| deepseek-v4.1-flash | B | supported | 909 | 4 | 8,192 | 0 | $0.00045 |
| deepseek-v4.1-flash | E | supported | 19,039 | 2 | 38,272 | 0 | $0.00015 |
| deepseek-v4.1-flash | F | supported | 1,795 | 3 | 6,144 | 0 | $0.00019 |
| qwen4-35b | A | supported | 54,871 | 2 | 54,865 | 55,283 | $0.00435 |
| qwen4-35b | B | supported | 830 | 4 | 1,934 | 7,834 | $0.00069 |
| qwen4-35b | E | supported | 19,129 | 2 | 19,123 | 19,503 | $0.00154 |
| qwen4-35b | F | supported | 1,667 | 3 | 4,495 | 3,225 | $0.00031 |

DeepSeek's first requests were partly cached by earlier checks, so its costs here are too low to
forecast from. Every charge matched our own estimate. The real responses have the shape our
documentation-based samples assumed, plus some fields we do not use. Two of each model's are now
test data. The Claude and GPT samples have not been compared with real responses.

**Qwen's cache sometimes misses.** In 20 more runs of B and F ($0.0115), a request reused what the
one before it had cached 43 times out of 46. All three misses were in B, on requests sent within
0.1 s of the one before. A miss costs that request's full input, plus 25% to write it again. This
looks like the provider's timing, not our cache markers, so nothing was changed.

## Models for pilot stage 1

These are defaults, for Spencer to confirm. Changing one means a new entry, prices and preflight.

| Key | Model and upstream | Why |
|---|---|---|
| `deepseek-v4.1-flash` | `deepseek/deepseek-v4.1-flash-1214` at `deepinfra/fp8` | Newest low-cost DeepSeek. DeepSeek's own endpoint doubles its price at some hours, which the price file cannot express |
| `qwen4-35b` | `qwen/qwen4-35b-a3b` at `alibaba` | Newest low-cost Qwen with published weights, from its maker. Its cache markers work |

Both have 1M tokens of context, flat prices and a 16,000-token output limit, and use the provider's
default reasoning. In these easy runs that meant almost none.

## Forecast

For models that ran, it scales their measured spend to `--questions` and `--attempts` (40 and 3
unless given). Outages count towards cost, not runs. The 90% range comes from resampling whole
questions, so it only covers which questions were drawn.

`--also` prices models that have not run, using the tokens of those that have, for the choice between
Haiku and Luna, or Sonnet and Terra. The lower figure assumes every run finds its instructions in the
cache, and the higher that none does. It also counts requests that would reach long-context rates.
Another model may take more or fewer steps and count tokens differently, so this is a rough guide.

## Pilot stage 1

C and D are not in `STRATEGIES` in `setup.py` yet. Each entry names something that can be called with
no arguments, and `DiscoveryStrategy` needs C's skill or D's document, so each needs a small function
that supplies it. Then run `preflight` for C and D with both models, and start the pilot:

```
uv run python -m rest_gauntlet.benchmark run ~/.rest-gauntlet/runs/pilot-stage-1 --cases cases/dev/cases.yaml --strategies A,B,C,D,E,F --models deepseek-v4.1-flash,qwen4-35b --attempts 1 --seed 20261228 --ceiling 5
```

That is 120 runs. The $5 is the top of the plan's estimate, not an approved figure. Grade and report
as in [analysis.md](analysis.md).
