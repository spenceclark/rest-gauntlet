# Pilot of the harder questions

300 runs on 28 December 2026: the ten questions in [cases/dev-hard](../cases/dev-hard/README.md), five models,
six strategies, one attempt each, with the tool call limit at 60. It took 26 minutes. Two runs ended in a
network encryption error and were replaced. The records and reports are in `~/.rest-gauntlet/runs/pilot-hard`.

## Result

**The harder questions were not harder.** 281 of 300 passed (94%), against 263 of 300 (88%) for the first ten.

| Strategy | First ten, of 50 | Harder ten, of 50 | Both, of 100 |
|---|---:|---:|---:|
| A. Whole spec | 44 | 47 | 91 |
| B. Search | 46 | 45 | 91 |
| C. Search and skill | 45 | 49 | 94 |
| D. Search and annotations | 44 | 48 | 92 |
| E. 74 tools | 44 | 47 | 91 |
| F. Code Mode | 40 | 45 | 85 |

| Model | First ten, of 60 | Harder ten, of 60 |
|---|---:|---:|
| DeepSeek V4.1 Flash | 54 | 58 |
| Qwen4 35B | 52 | 52 |
| Haiku 5.5 | 53 | 59 |
| Luna | 51 | 54 |
| Mistral 5 Flash | 53 | 58 |

Over all 20 questions, C is 3 points ahead of B, with a 95% range of −4 to +10. F is 9 points behind C, with a
range of −16 to −2. That is the only one of the six pairs we compared where the range leaves out zero, and
the pairs were chosen after seeing the results. A to E are level. These ranges pool the five models and
resample the 20 questions. The first ten ran with 40 tool calls, not 60.

**If the sealed questions are like these, the scored run will probably not rank A to E on accuracy.** Twice
the questions narrows those ranges by about 30%, to roughly ±5 points, while the gaps are 1 to 3 points. It
would still compare cost, speed and API load, and F against the others.

## What each question does

| Question | Passed, of 30 | Separates | What went wrong |
|---|---:|---|---|
| `hard-02`, boards in packs of six | 27 | Strategies, for Qwen only | Qwen in A, B and E gave 113 packs, not 678 boards |
| `hard-06`, cost per litre | 26 | Strategies, for Qwen only | Qwen in B, E and F gave the price per pack. Haiku in F hit a limit |
| `hard-10`, no delivery date recorded | 26 | Partly models | Three runs gave a shipping date: Mistral in A and B, Qwen in B. DeepSeek in F hit a limit |
| `hard-05`, top three customers | 26 | Models | Luna in A, E and F miscounted. DeepSeek in F hit a limit |
| `hard-01`, orders completed late | 28 | Models | Luna in C and D left out one order |
| `hard-03`, orders sharing a batch | 29 | Models | Luna in D answered from a list that had been cut |
| `hard-09`, shared serial number | 29 | Nothing | Qwen in B saw the ambiguity, but wrote the wrong status word |
| `hard-04`, `hard-07`, `hard-08` | 30 each | Nothing | Everyone passed |

**Pack conversion is the clearest effect of a strategy so far.** Three questions need it: `hard-02`, `hard-06` and
`dev-06`. Qwen passed 6 of 6 in C and D, which carry the facts about packs, and 2 of 12 elsewhere. The other
models passed 24 of 24 in C and D and 46 of 48 elsewhere, so the facts only help a model that needs them.

**`hard-04`, `hard-09` and `hard-10` as one group:** 26 of 30 pairs got all three right. No pair always answered
or always asked. `hard-09` is much easier than `dev-09`, which 9 of 30 passed. In `hard-09` the first response
shows seven products. In `dev-09` one order has several dates, and nothing tells the model to stop and ask.

## Limits

| Limit | Value | Highest p95 of passed runs, any pair | Runs ended |
|---|---:|---:|---|
| Run seconds | 180 | 165 (Qwen, F) | 0 |
| Model requests | 24 | 23 (Qwen, F) | 1: DeepSeek, F, `hard-10` |
| Tool calls | 60 | 33 (Qwen, C) | 0 |
| Target requests | 100 | 49 (DeepSeek, F) | 2: DeepSeek, F, `hard-05` and Haiku, F, `hard-06` |
| Target seconds | 30 | 5 (Mistral, F) | 0 |

**`hard-05` and `hard-08` do not test the limits.** Their reference routes take about 15 requests, but half the
runs on `hard-05` used 6 or fewer, by adding up order lines and not counting units. `hard-08` used 18 for the
median run and 34 at most, and all 30 passed. The one limit hit, on `hard-05`, came from fetching orders and
shipments one at a time.

**F is where the limits matter.** Over 600 pilot runs, limits ended 8, and 5 of those were in F. They are a third
of F's 15 failures. The causes were:

- Scripts that ask for one record at a time, or read a whole table because a filter had the wrong name.
- The response cap. A cut response reaches the script as text that is not valid JSON. In 13 of F's 50 runs
  here a script failed on that. Most recovered by asking for fewer rows, which costs more requests.
- Not stopping. DeepSeek on `hard-10` had seen the empty delivery date by its seventh request, then searched
  until its model requests ran out.

**Run seconds are tighter than they look.** No run here ran out of time, and one of the 600 did. But Qwen is slow:
it passed `hard-08` in C with 14 model requests, an ordinary route, and that took 136 of the 180 seconds.
The two slowest passes, 148 and 165 seconds, were both `hard-02` in F. They used 20 and 23 model requests
on a question that needs three API requests, so those runs wandered.

**Decided after this review:** Spencer raised run seconds to 240, and asked for one automatic retry of lost
connections. The Qwen repeat below was dropped, because the API is being expanded.

Recommendation, for Spencer to decide before the freeze: raise run seconds from 180 to 240, by the same rule as
for tool calls. One run would be repeated, Qwen in A on `dev-06`. Keep the other limits, including model
requests, because only wandering runs came near 24. F has less room than the others, so say so when
reporting its score.

The cap cut something in 168 of 300 runs, and 157 of those passed. At least one wrong answer came from a cut
response: Luna in D on `hard-03`. Its miss on `hard-01` in C may be another, since both its lists were cut.

## Answer keys

Nothing suggests that a key is wrong. At least 26 of 30 runs gave exactly the expected answer on every
question. For `hard-10`, 26 runs in all six strategies chose
`information_unavailable`, and the three that gave a date used a shipping date, either the shipment's own or the order's, so the runs support keeping it.

## Cost and forecast

This pilot cost $1.40. The ledger shows $1.75, because it counts two requests that failed at their highest
possible cost. As before, Haiku's and Luna's costs are our estimates from token counts.

The scored run, for 40 questions, 3 attempts, 6 strategies and 5 models:

| Based on | Every question alike | Weighted to the planned mix |
|---|---:|---:|
| First ten questions | $17.49 | $18.77 |
| Harder ten questions | $16.81 | $17.69 |
| **All 20 questions** | **$17.15, 90% range $12.26 to $23.45** | **$18.23** |

By model, from all 20 and weighted: Haiku $7.73, Mistral $3.18, DeepSeek $2.49, Qwen $2.44 and Luna $2.38. It would
take 4 to 5 hours at four runs at a time.

**That leaves plenty of the $50.** After this pilot $48.60 is left. `dev-08` is the dearest question, at $1.92 for
the scored run against about $0.35 for the others, because it makes Haiku read very long lists. About 22 of
the 40 questions would have to be that dear to reach $48.60. If OpenRouter's Mistral offer ends, add about $3.

Connections to Anthropic and OpenAI failed with the same encryption error 3 times in about 1,340 requests over
the pilots, and never in about 2,470 to OpenRouter. At that rate the scored run would see about 20 such
outages. They can be replaced, at almost no cost. The cause is not known.
The automatic retry covers only 429 and 5xx responses, so it did not catch these. A lost connection is now retried once: see [run-loop.md](run-loop.md).

## Suggestions for the sealed questions

No type of question has separated A to E for every model, so harder questions alone may not rank them.

- **Questions like `dev-09`**, where one plausible answer hides another reading, are the only ones that most runs got
  wrong. They make the set harder, but so far they separate models: Haiku passed 4 of 6, Qwen 3, DeepSeek 2,
  and Luna and Mistral none.
- **Unit and pack questions** are the only ones that separated strategies, and only for Qwen. Adding more is
  a trade-off. They show what the facts in C and D are worth, but every one added favours C and D. The planned
  mix should decide how many there are, not these results.
- **Drop plain multi-step lookups.** `hard-04`, `hard-07` and `hard-08` need several joins, and every pair passed.
- **Long lists mostly find models that miscount.** They add cost, but do not separate strategies.
