# Pilot on 150 operations

600 runs on 28 December 2026: the 20 development questions, five models, six strategies, one attempt each, on the
[larger API](spec-150.md). It took 45 minutes. Records and reports are in `~/.rest-gauntlet/runs/pilot-150`.

**These results are exploratory.** They do not change [analysis-plan.md](analysis-plan.md).

## In short

- **The larger API did not make the questions harder.** 556 of 600 runs passed (93%). On the 19 questions that can
  be compared, 526 of 570 passed, against 514 with 74 operations.
- **Accuracy separates only the ends.** D passed 98 of 100 and F 85. A, B, C and E passed 92 to 94.
- **Cost and time separate more.** E was about 25% cheaper and 29% faster than B, with similar accuracy. A was as
  fast as E, but cost twice as much as B.
- **Distractors were rarely used, and no wrong answer came from one.** 43 of 600 runs requested any.
- **The scored run is forecast at $23.45**, and $44.66 of the $50 is left.

## Strategies

| Strategy | Passed, of 100 | Accuracy against B, points | Cost against B | Time against B | InvenTree requests against B | Spend |
|---|---:|---:|---:|---:|---:|---:|
| A. Whole spec | 92 | −1 (−5 to +3) | 2.06 (1.74 to 2.47) | 0.71 (0.62 to 0.82) | 0.97 | $1.59 |
| B. Search | 93 | | 1 | 1 | 1 | $0.50 |
| C. Search and skill | 94 | +1 (−5 to +6) | 0.88 (0.76 to 1.02) | 0.92 (0.78 to 1.07) | 1.01 | $0.53 |
| D. Search and annotations | 98 | +5 (+2 to +9) | 0.97 (0.87 to 1.07) | 0.94 (0.84 to 1.04) | 1.04 | $0.42 |
| E. 150 tools | 94 | +1 (−3 to +5) | 0.75 (0.66 to 0.87) | 0.71 (0.63 to 0.81) | 0.94 | $0.40 |
| F. Code Mode | 85 | −8 (−15 to −1) | 0.86 (0.72 to 1.03) | 1.11 (1.03 to 1.20) | 1.67 (1.26 to 2.11) | $0.32 |

Cost and time are ratios for a typical question, so 0.75 means 25% cheaper. The ranges are 95%, from redrawing the 20
questions. The report also has the plan's 99% intervals.

**D's lead is promising, not proven.** By the plan's rule it is a meaningful difference: the 99% interval is +1 to +10,
which already allows for five comparisons. But this is one attempt at 20 development questions. D beat B in five single
runs, three of them Qwen's, and lost none. With 74 operations, D was only 1 point ahead of B and 2 behind C. Two of its four
wins over C were C hitting limits on `dev-08`. The scored run will test D against B as planned.

**E and A are only cheap because of caching.** With every input token at full price, E would cost 2.1 times as much as
B, and A 8 times.

**Total spend tells a different story for C and F.** C cost less than B on a typical question, but slightly more in
total, because of `dev-08`.

**F's failures** were more varied than the others'. Of 15, five were on `dev-09`, three on `hard-10`, two each on
`dev-06`, `dev-08` and `hard-02`, and one on `dev-07`. Limits ended three of them.

By model: Haiku passed 115 of 120, DeepSeek 113, Mistral 111, Luna 110 and Qwen 107.

## Questions

| Question | Passed, of 30 | What went wrong |
|---|---:|---|
| `dev-09`, two possible dates | 9 | Most runs picked one date and did not say it was unclear. Luna and Mistral never did |
| `hard-10`, no delivery date | 24 | Five gave a shipping date. Qwen in F ran out of time |
| `dev-08`, stock shortfall | 26 | Three hit limits, and Qwen in F was wrong |
| `hard-02`, packs of six | 26 | Qwen in A, B and F counted packs, not boards. Luna in F gave 708 |
| `dev-06`, pack sizes | 27 | Qwen in B and F ignored packs. Haiku in F hit a limit |
| `dev-07`, `hard-06` | 28 each | Haiku in A and F, on `dev-07`. Qwen in A and Luna in E, on `hard-06` |
| `hard-01`, `hard-05` | 29 each | Luna, once each |
| The other eleven | 30 each | Nothing |

`dev-10` asks about a build order and can now be answered. All 30 runs did, using a lookalike endpoint that is the
right one for that question.

Qwen's pack problem is still there without the facts. On `dev-06`, `hard-02` and `hard-06` it passed 6 of 6 in C and D, and
6 of 12 elsewhere. With 74 operations it was 2 of 12.

## Lookalike and unrelated endpoints

| Strategy | Runs that tried one, of 100 | Share of requests | Runs that opened a definition |
|---|---:|---:|---:|
| A | 5 | 2.7% | |
| B | 8 | 4.7% | 17 |
| C | 4 | 1.5% | 5 |
| D | 9 | 4.4% | 14 |
| E | 5 | 4.9% | |
| F | 12 | 3.9% | |

- **Nearly all were lookalikes.** Unrelated endpoints got four requests, in two runs, both E.
- **Most were sensible checks.** On `hard-10`, runs looked in notes and the audit log for the missing date. On `dev-08`,
  41 requests went to build allocations, which really do reduce the free stock. Without that question, 40 runs made 142 distractor
  requests.
- **38 of the 43 runs passed (88%), and none of the other five got its answer from a distractor.** Two gave shipping
  dates from order records. Three hit limits. For DeepSeek on `dev-08`, build allocations used 8 of 63 tool calls in C and 28
  of 100 requests in F, so they helped to use up the limit.
- **Haiku** tried one only in F.
- C opened and tried the fewest. The counts are too small to say that its skill is the reason.

`dev-08` counts build allocations as a distractor, although its answer key subtracts them. **Whoever keeps the sealed
keys should check for the same thing**, and add such endpoints to the `needed` file.

## 150 operations against 74

The same 19 questions, without `dev-10`, whose answer changed. **Size is not the only difference.** The shortened
responses, the 240-second limit, the connection retry and the new facts in C and D came at the same time. The first ten questions
also ran with 40 tool calls before, not 60. Each side has one attempt per question.

| Strategy | Passed, of 95 | Change, points | Cost ratio | Time ratio | First request, tokens |
|---|---:|---:|---:|---:|---:|
| A | 86 to 87 | +1 (−4 to +6) | 1.48 (1.28 to 1.71) | 1.02 | 64,000 to 101,000 |
| B | 86 to 88 | +2 (−2 to +6) | 1.13 (1.04 to 1.24) | 1.02 | 900 to 900 |
| C | 89 to 89 | 0 (−3 to +3) | 1.01 (0.93 to 1.12) | 0.99 | 2,800 to 3,800 |
| D | 87 to 93 | +6 (+1 to +13) | 1.11 (1.01 to 1.22) | 1.03 | 900 to 900 |
| E | 86 to 89 | +3 (−1 to +7) | 1.23 (1.14 to 1.32) | 1.09 | 19,000 to 32,000 |
| F | 80 to 80 | 0 (−8 to +8) | 0.96 (0.88 to 1.05) | 0.94 | 1,800 to 1,800 |

D's six gains are not all due to its annotations. Mistral's on `dev-08` had hit the old 40-call limit, and Luna's on `hard-03`
had come from a cut list.

Passes by model and strategy, of 19, from 74 to 150 operations:

| Model | A | B | C | D | E | F | All, of 114 |
|---|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek | 19 to 19 | 18 to 18 | 17 to 17 | 18 to 19 | 18 to 18 | 16 to 16 | 106 to 107 |
| Qwen | 17 to 17 | 14 to 16 | 18 to 17 | 18 to 19 | 15 to 18 | 16 to 14 | 98 to 101 |
| Mistral | 17 to 17 | 17 to 18 | 18 to 18 | 17 to 18 | 18 to 17 | 18 to 17 | 105 to 105 |
| Haiku | 17 to 17 | 19 to 19 | 19 to 19 | 19 to 19 | 18 to 19 | 14 to 16 | 106 to 109 |
| Luna | 16 to 17 | 18 to 17 | 17 to 18 | 15 to 18 | 17 to 17 | 16 to 17 | 99 to 104 |

The larger catalogue mainly costs money where it is sent with every request, in A and E. Haiku pays most: every one of
its requests in A is now over 100,000 tokens, where the price is five times higher. That took Haiku in A from $0.53 to
$1.12 on these questions.

## The "response_incomplete" notice

**Models usually act on it.** 270 runs had a shortened response, and 256 passed (95%). After each of the 485:

| What the run did next | 150 operations | 74 operations, cut text |
|---|---:|---:|
| Asked the same endpoint again in another way | 393 (81%) | 377 (75%) |
| Made only other requests | 58 (12%) | 75 (15%) |
| Made no more requests | 34 (7%) | 53 (10%) |

This counts later requests, and does not prove that the notice caused them. **No wrong answer was traced to
a shortened response.** The three likeliest were Luna's on `hard-01`, `hard-02` and `hard-05`. In each, it went on to read every
row it needed, then left one out or added up wrongly.

**It fixed the problem in F.** A script failed on cut JSON in 18 of F's 100 runs before, and in none now. Runs with any
failed script fell from 33 to 8.

## Limits

| Limit | Value | Highest p95 of passed runs, any pair | Runs ended |
|---|---:|---:|---|
| Run seconds | 240 | 162 (Qwen, B) | 2: Qwen in C on `dev-08`, and in F on `hard-10` |
| Model requests | 24 | 21 (Qwen, B) | 0 |
| Tool calls | 60 | 56 (Mistral, D) | 1: DeepSeek, C, `dev-08` |
| Target requests | 100 | 71 (Mistral, F) | 2: Haiku on `dev-06` and DeepSeek on `dev-08`, both F |
| Target seconds | 30 | 7 (Mistral, D) | 0 |

`dev-08` causes most of this. It checks eight parts one by one, and its passed runs used up to 56 tool calls, 23 model
requests and 176 seconds. Sealed questions of that size will lose some runs to the
limits.

**For Spencer to decide before the freeze.** The rule that raised tool calls and run seconds, a passed run that came close,
now points at tool calls (56 of 60) and model requests (23 of 24). Qwen in C also ran out of time on `dev-08` after an ordinary route.
Recommendation: keep the limits as Spencer set them. Only `dev-08` and the unanswerable `hard-10` come near them, they
are the same for every strategy, and being able to finish in budget is part of what is tested. The alternative is 80 tool
calls and 32 model requests.

## Outages

- **Mistral was rate-limited.** OpenRouter returned 429 on 18 requests in 11 runs, all within 15 minutes. The automatic retry
  saved four runs, and seven became outages. In five of those, the second 429 came 3 seconds after the first, so a longer wait might help. All were replaced and finished. At this rate the scored run would have about 40.
- **A schedule stops after five failures in a row for one model.** The longest streak here was two. The scored run needs
  someone to watch for a stop, and resume it.
- **No connection was lost** in about 1,280 requests to Anthropic and OpenAI, after 3 in 1,340 before. So the new retry has not
  been needed yet.
- The fixture's content still matches its lock file after the run.

## Cost and forecast

Preflight cost $0.17 and all 30 pairs were supported, including 150 tools on every model. Haiku accepts 1,000,000 input
tokens, and its largest request here had 267,000. The pilot cost $3.76, or $3.81 in the ledger, which counts two cut-off requests at
their highest possible cost.

The scored run, for 40 questions, 3 attempts, 6 strategies and 5 models:

| Model | Every question alike | Weighted to the planned mix |
|---|---:|---:|
| Haiku 5.5 | $10.87 | $11.18, of which A is $7.01 |
| Mistral 5 Flash | $4.12 | $4.36 |
| Luna | $2.61 | $2.75 |
| Qwen | $2.58 | $2.63 |
| DeepSeek | $2.39 | $2.54 |
| **Total** | **$22.57, 90% range $17.72 to $28.02** | **$23.45, 90% range about $20 to $27** |

These are slight minimums, because the two cut-off requests are left out. The run would take about 4.5 hours at four at a time.

**It fits.** After the harder pilot, this preflight and this pilot, $44.66 of the $50 is left by recorded cost, or $44.26 by the ledger. The
forecast is up from $18.23 with 74 operations, mostly from Haiku in A. `dev-08` stands for $5.05 of it, so the sealed questions'
size matters most. If Mistral's 50% offer ends, add about $4.

## What this means for the scored run

- Accuracy will probably not rank A, B, C and E. D ahead and F behind are the two results worth testing.
- Cost and time look measurable: the gaps for A and E are larger than the 20% that the plan calls meaningful.
- The larger API raises the price of A and E, and did not change accuracy for the worse in any strategy.
