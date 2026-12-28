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
| D. Search and annotations | 9 | 9 | $0.0031 / $0.0034 | 11 / 21 |
| E. 74 tools | 9 | 8 | $0.0015 / $0.0021 | 5 / 12 |
| F. Code Mode | 9 | 8 | $0.0025 / $0.0023 | 10 / 27 |

**The questions may be too easy to tell strategies apart.** Seven of the ten were answered by all 12
pairs. Every failure was in one of these three:

| Question | Passed | What went wrong |
|---|---:|---|
| `dev-09`, "the date" of an order with several dates | 5 of 12 | Seven runs picked a date instead of asking which. They picked two different ones |
| `dev-06`, metres of wire still to be received | 8 of 12 | Only Qwen failed. B, E and F gave 6, the number of 100 m packs, and A ran out of time. C and D passed |
| `dev-08`, shortfall on a pending order | 9 of 12 | One wrong answer, and two runs that hit a limit |

For `dev-06`, C and D carry facts that packs must be converted and that the part's `ordering` field is
already in metres. That fits Qwen passing only there, but it is one question tried once.

No pass on `dev-06` shows that a model converted packs. All 12 runs, including the wrong ones, had a
response containing the part's `ordering` value of 600, which is the answer.

## Limits

| Limit | Value | Highest p95 of passed runs, any pair | Runs ended |
|---|---:|---:|---|
| Run seconds | 180 | 129 (Qwen, D) | 1: Qwen, A, `dev-06` |
| Model requests | 24 | 17 (DeepSeek D, Qwen D and Qwen F) | 0 |
| Tool calls | 40 | 32 (Qwen, D) | 1: DeepSeek, C, `dev-08` |
| Target requests | 100 | 66 (Qwen, F) | 1: DeepSeek, F, `dev-08` |
| Target seconds | 30 | 5 (Qwen, F) | 0 |

What happened in each run that a limit ended:

- **Qwen, A, `dev-06`.** Two long stretches of reasoning took 126 of the 180 seconds. Two responses were
  cut, both broad supplier part lists it did not need.
- **DeepSeek, C, `dev-08`.** It spent 19 calls reading the spec, then checked eight parts one at a time in
  each of three endpoints. The last eight, for stock, went past 40 calls. No response was cut.
- **DeepSeek, F, `dev-08`.** One script sent 72 small count requests, trying nine filters on eight parts.
  Cut responses played a smaller part: one script failed on a cut body, and fetching the parts again
  brought the total to about a dozen requests.

So the response cap did not cause these three, though it added to the last.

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
  requests, each within about 1 ms. Both runs passed. The likely cause, not proven, is a reused idle
  connection: the server closes one after 2 seconds, and the gateway's client keeps it for 5. A probe of
  about 100 requests did not reproduce it, but that is too few to show anything about a 1 in 500 event. At
  this rate the scored run would see about 12 per model. **Stage 1 ran without a fix.** Since then, and
  before stage 2, the gateway's client drops connections after 1 idle second. Stage 1 was not repeated,
  because both affected runs passed.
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
| Mistral 5 Flash, a suggestion | $3 to $4 | The same, at OpenRouter's price |

For all five models that is about **$14 to $18 with Haiku and Luna**, or **$91 to $130 with Sonnet and
Terra**. The plan first said $60 to $110 and $270 to $480.

- The DeepSeek and Qwen range covers only which questions were drawn. Qwen's cost in A is a lower bound,
  because the request that was cut off reported no cost.
- The Mistral, Claude and GPT ranges cover which model's tokens were used, and whether each run finds its
  instructions already cached. Both ends assume caching works on every turn within a run.
- Those rows are rough. The models may take more or fewer steps, reason more and count tokens
  differently, and only stage 2 can measure that. Stage 2 is a twelfth of the scored run for each model.

Mistral 5 Flash has not been called yet, so preflight has to confirm that it works with every strategy.
Two things could raise its cost. OpenRouter lists it at half Mistral's own price with no end date, so
without the discount it would be $6 to $8. Mistral's documentation also does not promise that caching is
automatic: with none at all it would be $10 to $11 at today's price. The pinned endpoint is `mistral/zdr`. The
cheaper `mistral/contributor` was passed over because its data terms are not clear.

Haiku would pay its higher long-context rate on 1 to 4 requests in strategy A, out of 36 to 50, and on
none elsewhere. The forecast includes that.
