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
  spec, fixture, endpoint labels, concurrency, a model's settings or price, or the code. It names what
  changed. Code means `src/rest_gauntlet/`, `worker/` and `uv.lock`, without the reporting parts. Uncommitted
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

### Results on 150 operations

28 December 2026, question `smoke-ipn`, one attempt each, $0.17 in total. **All 30 pairs are supported**, including strategy
E's 150 tools on every model. A's first request was 84,000 to 94,000 tokens, except 149,662 for Haiku, which accepts
1,000,000. E's was 19,000 to 44,000. The full table is in `~/.rest-gauntlet/runs/preflight-150-20261228`.

### Results on 74 operations

28 December 2026, question `smoke-ipn`, one attempt each, $0.055 in total. All 30 pairs are
supported. The upstreams' regions are not listed.

| Model | Strategy | Result | First request, input tokens | Requests | Cache reads | Cache writes | Cost |
|---|---|---|---:|---:|---:|---:|---:|
| deepseek-v4.1-flash | A | supported | 59,527 | 2 | 119,424 | 0 | $0.00038 |
| deepseek-v4.1-flash | B | supported | 909 | 4 | 8,192 | 0 | $0.00045 |
| deepseek-v4.1-flash | C | supported | 2,729 | 2 | 5,376 | 0 | $0.00009 |
| deepseek-v4.1-flash | D | supported | 909 | 4 | 6,528 | 0 | $0.00038 |
| deepseek-v4.1-flash | E | supported | 19,039 | 2 | 38,272 | 0 | $0.00015 |
| deepseek-v4.1-flash | F | supported | 1,795 | 3 | 6,144 | 0 | $0.00019 |
| qwen4-35b | A | supported | 54,871 | 2 | 54,865 | 55,283 | $0.00435 |
| qwen4-35b | B | supported | 830 | 4 | 1,934 | 7,834 | $0.00069 |
| qwen4-35b | C | supported | 2,633 | 4 | 8,421 | 3,500 | $0.00033 |
| qwen4-35b | D | supported | 830 | 4 | 6,608 | 4,304 | $0.00039 |
| qwen4-35b | E | supported | 19,129 | 2 | 19,123 | 19,503 | $0.00154 |
| qwen4-35b | F | supported | 1,667 | 3 | 4,495 | 3,225 | $0.00031 |
| mistral-5-flash | A | supported | 53,488 | 2 | 53,248 | 0 | $0.00637 |
| mistral-5-flash | B | supported | 703 | 4 | 3,584 | 0 | $0.00062 |
| mistral-5-flash | C | supported | 2,479 | 4 | 7,168 | 0 | $0.00098 |
| mistral-5-flash | D | supported | 703 | 4 | 3,072 | 0 | $0.00070 |
| mistral-5-flash | E | supported | 19,000 | 2 | 0 | 0 | $0.00405 |
| mistral-5-flash | F | supported | 1,530 | 3 | 0 | 0 | $0.00170 |
| haiku-5.5 | A | supported | 94,661 | 2 | 94,657 | 95,383 | $0.01291 |
| haiku-5.5 | B | supported | 1,242 | 3 | 3,232 | 2,718 | $0.00044 |
| haiku-5.5 | C | supported | 3,759 | 2 | 3,755 | 4,481 | $0.00063 |
| haiku-5.5 | D | supported | 1,242 | 3 | 4,450 | 1,460 | $0.00029 |
| haiku-5.5 | E | supported | 26,716 | 2 | 26,712 | 27,275 | $0.00371 |
| haiku-5.5 | F | supported | 2,627 | 3 | 5,956 | 3,908 | $0.00068 |
| luna-6 | A | supported | 55,359 | 2 | 55,356 | 55,728 | $0.00754 |
| luna-6 | B | supported | 458 | 4 | 4,169 | 3,359 | $0.00054 |
| luna-6 | C | supported | 2,223 | 4 | 10,593 | 6,105 | $0.00091 |
| luna-6 | D | supported | 458 | 4 | 4,423 | 4,791 | $0.00082 |
| luna-6 | E | supported | 11,587 | 2 | 11,584 | 11,935 | $0.00162 |
| luna-6 | F | supported | 1,184 | 3 | 7,785 | 6,978 | $0.00106 |

DeepSeek's first requests were partly cached by earlier checks, so its costs here are too low to
forecast from. Every charge that OpenRouter reported matched our own estimate. Anthropic and OpenAI
report token counts but no charge. The real responses have the shape our
documentation-based samples assumed, plus some fields we do not use. Two each of DeepSeek's and
Qwen's are now test data. The Claude and GPT responses had the token counts we expected, but the samples in the tests are still
the ones based on documentation.

**A discounted price** stops preflight unless `config/prices.toml` records the same `discount`. Mistral's
50% offer is recorded there, with Spencer's agreement.

**Qwen's cache sometimes misses.** In 20 more runs of B and F ($0.0115), a request reused what the
one before it had cached 43 times out of 46. All three misses were in B, on requests sent within
0.1 s of the one before. A miss costs that request's full input, plus 25% to write it again. This
looks like the provider's timing, not our cache markers, so nothing was changed.

## Models

Claude suggested the exact DeepSeek and Qwen models, and Spencer has since confirmed them. Spencer chose
the other three. Changing one means a new entry, prices and preflight.

| Key | Model and upstream | Why |
|---|---|---|
| `deepseek-v4.1-flash` | `deepseek/deepseek-v4.1-flash-1214` at `deepinfra/fp8` | Newest low-cost DeepSeek. DeepSeek's own endpoint doubles its price at some hours, which the price file cannot express |
| `qwen4-35b` | `qwen/qwen4-35b-a3b` at `alibaba` | Newest low-cost Qwen with published weights, from its maker. Its cache markers work |
| `mistral-5-flash` | `mistralai/mistral-5-flash` at `mistral/zdr` | On offer at OpenRouter. The cheaper endpoint's data terms are not clear |
| `haiku-5.5` | `claude-haiku-5-5`, direct from Anthropic | Chosen over Sonnet after stage 1 |
| `luna-6` | `gpt-6-luna`, direct from OpenAI | Chosen over Terra after stage 1 |

DeepSeek and Qwen have 1M tokens of context and flat prices. All five have a 16,000-token output
limit and use the provider's default reasoning. In DeepSeek's and Qwen's preflight runs, on one easy
question, that meant almost none. In the scored run, reasoning was 67% and 74% of their output. The
[report](benchmark-report.md#models) lists each model's default.

## Forecast

For models that ran, it scales their measured spend to `--questions` and `--attempts` (40 and 3
unless given). Outages count towards cost, not runs. The 90% range comes from resampling whole
questions, so it only covers which questions were drawn. ≥ marks a total that leaves out requests of
unknown cost, such as lost connections.

`--also` prices models that have not run, using the tokens of those that have, for the choice between
Haiku and Luna, or Sonnet and Terra. The lower figure assumes every run finds its instructions in the
cache, and the higher that none does. It also counts requests that would reach long-context rates.
Another model may take more or fewer steps and count tokens differently, so this is a rough guide.

## Pilot stage 1

```
uv run python -m rest_gauntlet.benchmark run ~/.rest-gauntlet/runs/pilot-stage-1 --cases cases/dev/cases.yaml --strategies A,B,C,D,E,F --models deepseek-v4.1-flash,qwen4-35b --attempts 1 --seed 20261228 --ceiling 5
```

That is 120 runs. The $5 is the top of the plan's estimate, not an approved figure. Grade and report
as in [analysis.md](analysis.md). The review is in [pilot-stage-1.md](pilot-stage-1.md).

## Pilot stage 2

```
uv run python -m rest_gauntlet.benchmark run ~/.rest-gauntlet/runs/pilot-stage-2 --cases cases/dev/cases.yaml --strategies A,B,C,D,E,F --models mistral-5-flash,haiku-5.5,luna-6 --attempts 1 --seed 20261228 --ceiling 4.80
```

That is 180 runs, reviewed in [pilot-stage-2.md](pilot-stage-2.md). The Claude app hides
`ANTHROPIC_API_KEY` from programs it starts, so this needs a normal terminal, or the key passed on from
the Windows user variables.

## Pilot of the harder questions

```
uv run python -m rest_gauntlet.benchmark run ~/.rest-gauntlet/runs/pilot-hard --cases cases/dev-hard/cases.yaml --strategies A,B,C,D,E,F --models deepseek-v4.1-flash,qwen4-35b,mistral-5-flash,haiku-5.5,luna-6 --attempts 1 --seed 20261228 --ceiling 5
```

That is 300 runs, reviewed in [pilot-hard.md](pilot-hard.md).

## Pilot on 150 operations

```
uv run python -m rest_gauntlet.benchmark run ~/.rest-gauntlet/runs/pilot-150 --cases ~/.rest-gauntlet/runs/cases-150/cases.yaml --strategies A,B,C,D,E,F --models deepseek-v4.1-flash,qwen4-35b,mistral-5-flash,haiku-5.5,luna-6 --attempts 1 --seed 20261228 --ceiling 7.80
```

That is 600 runs, reviewed in [pilot-150.md](pilot-150.md). `cases-150` joins `cases/dev` and `cases/dev-hard` in one file, and
their keys in another, because a schedule takes one file.
