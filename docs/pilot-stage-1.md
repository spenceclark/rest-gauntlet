# Pilot stage 1

120 runs on 28 December 2026: DeepSeek V4.1 Flash and Qwen4 35B, six strategies, the ten development
questions, one attempt each, four at a time. All 120 finished, with no outages, in 14 minutes. Nothing
was changed or rerun. The records, report and forecast are in `~/.rest-gauntlet/runs/pilot-stage-1`.

## Results

106 of 120 passed. Differences this small, over ten questions, do not separate the strategies.

| Strategy | DeepSeek | Qwen | Cost per run, DeepSeek / Qwen | Median seconds, DeepSeek / Qwen |
|---|---:|---:|---:|---:|
| A. Whole spec | 10 | 9 | $0.0027 / ≥ $0.0048 | 6 / 28 |
| B. Search | 9 | 9 | $0.0034 / $0.0030 | 13 / 32 |
| C. Search and skill | 8 | 9 | $0.0027 / $0.0029 | 14 / 23 |
| D. Search and annotations | 9 | 9 | $0.0031 / $0.0034 | 12 / 21 |
| E. 74 tools | 9 | 8 | $0.0015 / $0.0021 | 5 / 13 |
| F. Code Mode | 9 | 8 | $0.0025 / $0.0023 | 11 / 27 |

**The questions may be too easy to tell strategies apart.** Seven of the ten were answered by all 12
pairs. Every failure was in one of these three:

| Question | Passed | What went wrong |
|---|---:|---|
| `dev-09`, "the date" of an order with several dates | 5 of 12 | Seven runs picked a date instead of asking which. They picked two different ones |
| `dev-06`, metres of wire still to be received | 8 of 12 | Only Qwen failed. B, E and F gave 6, the number of 100 m packs, and A ran out of time. C and D passed |
| `dev-08`, shortfall on a pending order | 9 of 12 | One wrong answer, and two runs that hit a limit |

For `dev-06`, C and D carry facts that packs must be converted and that the part's `ordering` field is
already in metres. That fits Qwen passing only there, but it is one question tried once.

## Limits

| Limit | Value | Highest p95 of passed runs, any pair | Runs ended |
|---|---:|---:|---|
| Run seconds | 180 | 129 (Qwen, D) | 1: Qwen, A, `dev-06` |
| Model requests | 24 | 17 (DeepSeek, D) | 0 |
| Tool calls | 40 | 32 (Qwen, D) | 1: DeepSeek, C, `dev-08` |
| Target requests | 100 | 66 (Qwen, F) | 1: DeepSeek, F, `dev-08` |
| Target seconds | 30 | 5 (Qwen, F) | 0 |

With ten runs in each pair, p95 is simply the slowest or largest. Recommendation: keep every limit for
stage 2. Passed runs all had room, and the three hits were on three different limits. Model time is 97%
of run time, so a slower Claude or GPT model is the likeliest reason to raise the 180 s. Any change
applies to all models and means repeating affected runs.

## Truncation

The response cap cut at least one response in 46 runs, and 41 of those passed. Most cuts were on
`/api/stock/` (42), sales order allocations (17) and purchase orders (15). Models generally recovered by
filtering or asking for fewer rows, so the cap looks workable.

F has two caps. The shared one cut 13 responses for DeepSeek and 12 for Qwen inside the sandbox, and some
scripts then failed on JSON that had been cut. Code Mode's own cap also cut 21 results sent back to the model, over
half of them parts of the spec that a script had returned whole.

## Other checks

- **Escaped bodies.** `api_get` sends each body as an escaped string, which makes results 14% longer in
  characters. This affects A to D and not E. It explains only a little of E's lower cost.
- **D's annotations.** 19 of D's 20 runs opened a lookup that showed at least one. The other was `dev-10`,
  which needs none.
- **"next" links.** No run tried to follow one. All 10 denied requests but two were for build orders,
  which are out of scope. Of the other two, one was for `/api/location/` and one put its query in the path.
- **Dropped connections.** The server closed the connection without answering in 2 of about 1,040
  requests. Both runs passed. The cause is not known: a probe did not reproduce it, and neither
  server worker restarted at those times. At this rate the scored run would see about 12 per model. The gateway could reconnect
  once when nothing was received, but that is a change to shared behaviour, so it was not made.
- **Qwen's cache.** 12% of follow-up requests did not find what the one before had cached. The forecast
  includes this.
- **Format repairs.** Two in 120 runs.

## Cost and forecast

The runs cost $0.34. The ledger shows $0.38, because it counts one request that was cut off by the time
limit at its highest possible cost.

For the scored run of 40 questions, 3 attempts and 6 strategies:

| Models | Forecast | Basis |
|---|---:|---|
| DeepSeek and Qwen | $4.11, range $3.32 to $4.97 | Their own runs. About 2.5 hours, four runs at a time |
| Haiku 5.5 and Luna | $7 to $10 | DeepSeek's and Qwen's tokens at Claude's and GPT's prices |
| Sonnet 5.6 and Terra | $84 to $122 | The same |

Mistral is not included, because no model is chosen. The Claude and GPT rows are rough. Those models may
take more or fewer steps, reason more and count tokens differently, and only stage 2 can measure that.
Stage 2 is a twelfth of the scored run for each model. The plan's earlier figures were $60 to $110 and
$270 to $480 for all five models.

Haiku would pay its higher long-context rate on 1 to 4 requests in strategy A, out of 36 to 50, and on
none elsewhere. The forecast includes that.
