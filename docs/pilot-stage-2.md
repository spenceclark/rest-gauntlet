# Pilot stage 2

180 runs on 28 December 2026: Haiku 5.5, Luna and Mistral 5 Flash, six strategies, the ten development
questions, one attempt each, four at a time. It took 7 minutes. One Haiku run failed on a network
encryption error and was replaced. The limits were the same as in [stage 1](pilot-stage-1.md). The
records, report and forecast are in `~/.rest-gauntlet/runs/pilot-stage-2`, and those for both stages
together are in its `both` folder.

## Results

157 of 180 passed, out of 10 for each pair:

| Strategy | Haiku | Luna | Mistral | Cost per run, Haiku / Luna / Mistral | Median seconds, Haiku / Luna / Mistral |
|---|---:|---:|---:|---:|---:|
| A. Whole spec | 8 | 8 | 9 | $0.0283 / $0.0027 / $0.0041 | 8 / 5 / 6 |
| B. Search | 10 | 9 | 9 | $0.0042 / $0.0027 / $0.0038 | 10 / 10 / 8 |
| C. Search and skill | 10 | 9 | 9 | $0.0149 / $0.0031 / $0.0039 | 7 / 7 / 8 |
| D. Search and annotations | 10 | 8 | 8 | $0.0129 / $0.0024 / $0.0038 | 7 / 8 / 8 |
| E. 74 tools | 9 | 9 | 9 | $0.0106 / $0.0015 / $0.0026 | 6 / 5 / 6 |
| F. Code Mode | 6 | 8 | 9 | $0.0036 / $0.0027 / $0.0037 | 12 / 10 / 10 |

Over both stages 263 of 300 passed: A 44 of 50, B 46, C 45, D 44, E 44 and F 40. With ten questions
tried once, this does not rank the strategies.

| Question | Passed | What went wrong |
|---|---:|---|
| `dev-09`, "the date" of an order with several dates | 4 of 18 | Fourteen runs picked a date instead of asking which. Only Haiku asked, in A to D. In stage 1, 5 of 12 passed |
| `dev-07`, an order's total after discounts | 15 of 18 | Haiku and Luna in A, and Haiku in F, had every line but gave a wrong total. None ran code for the sum, though F could have |
| `dev-08`, shortfall on a pending order | 15 of 18 | Luna made the same mistake in D and F, by leaving out stock that was partly allocated. Mistral in D ran out of tool calls |
| `dev-01`, `dev-05`, `dev-06` | 17 of 18 each | All Haiku, in A, F and F. It left an order out, gave the wrong batch from a correct table, and hit a limit |

The other four were answered by every pair. **The questions may still be too easy to separate the
strategies**, as in stage 1.

## Limits

Both stages together, 300 runs:

| Limit | Value | Highest p95 of passed runs, any pair | Runs ended |
|---|---:|---:|---|
| Run seconds | 180 | 129 (Qwen, D) | 1: Qwen, A, `dev-06` |
| Model requests | 24 | 17 (three pairs) | 0 |
| Tool calls | 40 | **39 (Mistral, B)** | 2: DeepSeek, C and Mistral, D, both `dev-08` |
| Target requests | 100 | 66 (Qwen, F) | 2: DeepSeek, F, `dev-08` and Haiku, F, `dev-06` |
| Target seconds | 30 | 8 (Mistral, F) | 0 |

The two runs that a limit ended in stage 2:

- **Mistral, D, `dev-08`.** It checked eight parts one at a time in two rounds of stock requests, then
  started a third round in another endpoint, which went past 40.
- **Haiku, F, `dev-06`.** The response cap was a main cause. Pages of 100 rows were cut, so its script could
  not read them. It went down to 5 rows a page, then sent one request for each of 63 orders. It had also
  missed the filter that would have found the line directly.

**Recommendation: raise tool calls from 40 to 60, and keep the rest.** The spec says to raise a limit when
ordinary correct routes have too little room. On `dev-08`, Mistral passed with 39 calls in B and 37 in C, so
a slightly larger order would have failed. No other run reached the limit.

**Since then, Spencer agreed, and the limit is 60.** The tables here still show the pilot as it ran, at 40.
The two runs that the old limit ended were repeated once each on `dev-08`, for $0.02:

| Run | Result at 60 | Tool calls | Directory in `~/.rest-gauntlet/runs` |
|---|---|---:|---|
| DeepSeek, C | Passed, in 69 s | 55 | `tool-limit-60-deepseek-c` |
| Mistral, D | Hit the limit again, after 33 s | 61 | `tool-limit-60-mistral-d` |

DeepSeek needed the extra room. Mistral had already fetched the unallocated stock of the four parts it was unsure
of by call 53. It then asked for transfer orders for all eight parts, which went past 60. That is a model
checking more than it needs to, so a higher limit is not recommended. The two results are not added to
the scores above.

## Truncation

The response cap cut something in 59 runs, and 55 of those passed. Most cuts were again on `/api/stock/`.
Together with stage 1 that is 105 runs, of which 96 passed. The cap contributed to two runs that hit
a limit, both in F. No wrong answer in stage 2 came from a cut response. `dev-01` is the closest: Haiku's list
was cut, but it fetched the rest, and the order it left out was in the part it could see.

## Other checks

- **Dropped connections.** None in about 1,180 InvenTree requests, after 2 in 1,040 in stage 1. That fits the
  fix made between the stages, but at the old rate there would be none about one time in ten.
- **Haiku's outage.** The connection to Anthropic failed with `bad record mac`, 20 ms into a request. It
  happened once in about 940 model requests. An outage is not a wrong answer, so it can be replaced.
- **Denied requests.** All were for build orders, in `dev-10`, which are out of scope.
- **Format repairs.** Two, both Haiku. One of those runs passed.

## Cost

Stage 2 cost $1.14: Haiku $0.75, Luna $0.15 and Mistral $0.22, plus a small allowance for the request that
failed. With preflight and a check of Mistral's cache it was $1.29, of a $5 ceiling.

Only Mistral's figure is a charge that the provider stated. Haiku's and Luna's are token counts at the
published prices. Adding up the raw counts separately gave the same totals, but at the same prices, so
**compare them with the Anthropic and OpenAI usage pages**. With preflight, Anthropic should show about
$0.76 and OpenAI about $0.16, plus anything else those keys did that day. The raw counts are in
`records.jsonl`, under `native`.

**Haiku's long requests cost the most.** Above 100,000 input tokens, cached ones included, it
charges five times as much for the whole request. The
whole spec is about 95,000 tokens for Haiku, so strategy A passes that point soon after it starts. Only 24
of about 310 requests were that long, but they made up 73% of Haiku's cost. `dev-08` alone was 57%,
because its stock lists also took C, D and E past it.

**Mistral's cache is unreliable.** It is automatic, but 79 of 256 follow-up requests did not find most of
what the one before had sent. A and E almost always did. The forecast includes this. Haiku never missed.
Luna missed only 17 of 260, in B and D, probably because the first request was too short to be cached.

## Forecast for the scored run

40 questions, 3 attempts, 6 strategies and 5 models, all from their own pilot runs:

| Model | Pilot's mix of questions | Planned mix of questions |
|---|---:|---:|
| Haiku 5.5 | $8.94 | $9.63 |
| DeepSeek and Qwen | $4.11 | $4.46 |
| Mistral 5 Flash | $2.63 | $2.75 |
| Luna | $1.81 | $1.93 |
| **Total** | **$17.49, 90% range $12.49 to $23.21** | **about $18.76** |

The first column treats all ten pilot questions alike. The second weights them to the 40 planned
questions, which have more of some categories. It is rough, because four of the seven categories have only
one pilot question.

It would take about 4 hours at four runs at a time.

- The range covers only which questions were drawn. The largest unknown is how many of the 40 questions make
  Haiku read long lists, as `dev-08` does.
- Preflight had just filled the caches, and runs of one pair will be further apart in the scored run. If every
  Haiku run in A had to write its instructions again, that would add about $1.30.
- If OpenRouter's Mistral offer ends, Mistral would cost about $5.30. Preflight stops when the listed discount or
  price differs from `config/prices.toml`, so run it again just before the scored run.
- If Haiku's cache stopped working, Haiku alone would cost about $26. It worked on every request here.
