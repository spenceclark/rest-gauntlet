# Analysis plan for the scored run

**Spencer approved the four choices under "Decisions" on 28 December 2026.** The rest of the plan was in the
same draft. It is tagged with the rest of the freeze at gate G3, before any scored run. Any change since approval is listed at the end with its date and reason. From the freeze on, the
article reports both versions.

The scored run is 40 sealed questions, 6 strategies, 5 models and 3 attempts: 3,600 runs, or 600 for each
strategy. The API has 150 operations: the 74 from the pilots and 76 distractors.

## In short

- The story is expected to be cost and speed, so **each is tested in its own right, and accuracy decides how a
  saving may be described**.
- Five comparisons count as confirmatory: **A, C, D, E and F, each against B**.
- Each is tested on **accuracy, cost and time**, averaged over the five models. That makes 15 tests.
- A difference needs a 99% interval that leaves out "no difference". It is called meaningful from
  **5 points** of accuracy, or **20%** of cost or time.
- Everything else is exploratory and labelled so.

## Main outcomes

| Outcome | For one run | Compared as | Role |
|---|---|---|---|
| Accuracy | Passed or not, by the frozen grader | Difference in pass rate, in points | Confirmatory |
| Cost | USD for all its model requests, with caching as it happened | Ratio for a typical question | Confirmatory |
| Time | Seconds from start to final answer, with retries but without the wait before one that follows a provider error | Ratio for a typical question | Confirmatory |
| API load | Requests sent to InvenTree | Ratio of totals | Main table, but exploratory |

**Ratio for a typical question.** For each question and model, divide one strategy's mean over its scored
attempts by B's. Then take the geometric mean over the models, and over the questions. A ratio of 0.80 means 20% cheaper or faster.

It treats every question alike, so it does not say what the whole run cost. **Total spend, median and p95
time are always shown beside it.** They can disagree. In the pilots C was 7% cheaper than B on a typical
question, but 14% dearer by total spend, averaged over
models, because one question made Haiku read very long lists. If the two point in
different directions, the headline must give both.

API load stays exploratory to keep the number of tests down. F's higher load was already plain in the pilots.

## Confirmatory comparisons

B is the reference because each of the others changes one main thing about it:

| Comparison | Question it answers |
|---|---|
| A against B | Is it better to put the whole spec in the prompt than to search it? |
| C against B | What does always-loaded domain guidance add? |
| D against B | What do annotations in the looked-up spec add? |
| E against B | Is it better to give the model one tool for each operation? |
| F against B | Is it better to let the model write code? |

Results are averaged over the five models with equal weight, so an expensive model does not dominate. They
describe these five models, not models in general. The spec asks for comparisons within each model. Those are
still reported, for all 15 pairs, but as exploratory: with one model at a time the intervals are too wide to
settle much.

## Questions, attempts and intervals

- **The question is the unit.** The three attempts are combined within each question first. They are never
  treated as 120 independent results.
- **All 40 questions count equally**, including the four that cannot be answered.
- **Intervals** come from a paired bootstrap that redraws whole questions. Both strategies and all five models
  keep the same questions. Ratios use 100,000 redraws with seed 20261228, on the log scale.
- **No early looks.** While it runs, only progress, outages and spend are watched. No pass rates, and no costs
  or times by strategy, until the run ends.
- **If the spend cap stops the run**, the confirmatory analysis uses only completed rounds. The schedule
  finishes every first attempt before any second, so a completed round is balanced.

## Many comparisons

Each interval for a difference is at 99%. With five comparisons, that keeps the chance of any false difference
to about 5% **within each outcome**. Over all 15 tests it could reach about 15%, and the report says so.

"Tie" and "no meaningful loss" use 95% intervals, without adjustment. If every strategy were truly just past
the margin, the chance of wrongly clearing at least one of the five would be up to about 12%. The report says that too.

Exploratory intervals are at 95% without adjustment. Some will leave out "no difference" by chance, so
they may suggest something to test, not support a headline.

## What counts as a difference or a tie

| Label | Rule |
|---|---|
| **Meaningful difference** | The 99% interval leaves out no difference, and the estimate is at least 5 points, or a ratio of 0.80 or less, or 1.25 or more |
| **Small difference** | The 99% interval leaves out no difference, but the estimate is below that size |
| **Tie** | The 99% interval includes no difference, and the whole 95% interval is within 5 points, or between 0.80 and 1.25 |
| **Inconclusive** | Anything else. This is never written as "the same" |

Five points is two questions in 40. A tie uses 95% because the 99% interval would rarely fit. Each one still
has at most about a 2.5% chance of being called wrongly.

A saving is worded by what accuracy allows:

| Accuracy against B | Wording for a strategy that is cheaper or faster |
|---|---|
| Lower end of the 95% interval is above −5 points | "Cheaper, with no meaningful loss of accuracy" |
| 99% interval is wholly below zero | "Cheaper, but less accurate" |
| Neither | "Cheaper. A meaningful loss of accuracy was not ruled out" |

If the first two both hold, the wording is "cheaper, with a small loss of accuracy".

## Failures, outages and retries

| Event | Accuracy | Cost, time and load |
|---|---|---|
| Wrong answer, wrong status or bad format | Fail | Counted |
| Limit reached, including 240 seconds | Fail | Counted as used. Time stops at the limit, so it understates a run that would have gone on |
| Request the provider rejects, such as one too long for the model | Fail | Counted |
| Request retried after a 429, 5xx or confirmed connection failure, and the run goes on | Scored as usual | Counted, except the wait after a 429 or 5xx, which is reported separately. Retries are reported by strategy and model |
| Outage: the retry fails too | Not scored. Replaced, and never because of a wrong answer | Only its cost, in total spend. Left out of the ratios |
| Still an outage after three replacements | Missing | Left out |

- **Missing attempts.** The question uses the attempts it has. If a strategy has none for a question and model,
  that question and model are left out of its comparison with B. If any attempts are missing, the accuracy results are
  repeated with them counted as failures.
- **A model that cannot run a strategy**, such as one that refuses 150 tools, is reported as unsupported. That means
  its provider refused every request of every run. If it answered even one, the refused runs are failures. It is
  left out of that comparison on both sides, and the result names the models it covers.
- **An unknown cost** is never counted as zero. A run with one is left out of the cost ratio, and marks total
  spend with ≥.
- **A faulty question or answer key** is corrected and regraded, or dropped, for every strategy at once. The
  decision is made without looking at results by strategy, and results are given with and without it.

Two checks are fixed now and cannot replace the main result: time without runs that had a retry, and
cost with every input token at the uncached price. The second shows how much a saving relies on caching.

## Use of the distractors

All of this is exploratory, because the pilots had no distractors.

`cases/operation-labels.yaml` gives each of the 150 operations one label, and is kept out of every prompt and tool: **relevant**
(the 74), **lookalike** (such as build allocations beside stock allocations) or **unrelated** (such as
notifications). The report matches each request's path to an operation, then gives, by strategy and model:

| Measure | What it shows |
|---|---|
| Runs that tried at least one distractor, for lookalikes and unrelated separately | The main measure of picking the wrong endpoint |
| Share of all requests that were for a distractor | How much effort goes to them |
| Runs that opened a distractor's definition, in B, C and D | Being drawn to it before calling it |
| Requests to a path that is in no operation | Invented endpoints |
| Pass rate, cost and time of runs that did and did not try a distractor | Whether it goes with failure. This does not show cause, because hard questions may prompt both |

- **A try counts whether the gateway sent it or refused it.** The gateway allows exactly the 150 operations.
- **A distractor that a question needs is not one for that question.** `dev-10` asks for a build order's target date,
  so `build_list` counts as relevant there, and so does `build_retrieve`, on the same resource. The list of such
  questions is made from the reference routes in the answer keys. If another correct route uses a distractor on a
  different resource, whoever keeps the keys adds it by hand, before the scored run.
- A call to a distractor is not always a mistake. It may be a sensible check, so the report says "distractor
  request", not "error".
- **Choosing wrongly among the 74 is not measured.** It would need a list of acceptable operations for each question,
  and a reference route is only one correct way.
- In A and E every definition is in view from the start, and in F a script may read many at once. So only their
  requests can be compared, not what they looked at.
- The pilots give only a hint. Refused requests there were nearly all for build orders, in the question that asks
  about one.

**No new record fields are needed.** Records already hold each request's method and path, each tool call with its
arguments, and each failed model request with its error. The report counts retries after a provider error apart
from retries after a lost connection.

## Expected precision

From the 20 pilot questions, with one attempt each and 74 operations. If those questions were
typical, a study of 40 would usually land in these ranges:

| Against B | Accuracy, points | Cost ratio | Time ratio |
|---|---:|---:|---:|
| A | 0 (−6 to +6) | 1.53 (1.38 to 1.69) | 0.72 (0.65 to 0.79) |
| C | +3 (−4 to +9) | 0.93 (0.79 to 1.09) | 0.91 (0.76 to 1.07) |
| D | +1 (−7 to +8) | 1.00 (0.91 to 1.09) | 0.93 (0.82 to 1.04) |
| E | 0 (−6 to +6) | 0.64 (0.53 to 0.75) | 0.62 (0.53 to 0.71) |
| F | −6 (−13 to +1) | 0.97 (0.85 to 1.10) | 1.17 (1.08 to 1.29) |

Each cell gives the pilot's value and the range holding 99% of such studies. **They are not predictions for 150
operations.** They show that cost and time can be settled for gaps of about 20%, while accuracy can be settled only for
gaps of about 6 points or more. Three attempts should narrow the accuracy ranges, but the pilots
cannot say by how much.

So a tie on accuracy is uncertain. If two strategies were truly equal, a 5-point margin would show a tie
somewhere between 17% and 93% of the time, and "no meaningful loss" between 59% and 97%. The low figures
assume that extra attempts add nothing, and the high ones that they remove as much noise as possible.
They assume a normal distribution and a 95% interval of ±4.5 points, or ±2.6 with the noise removed.

`uv run python scripts/check_plan_precision.py ~/.rest-gauntlet/runs` reproduces the ranges and
those chances, and also tests the intervals.
For the measures chosen here, the 99% intervals contained the right value in 97% to 100% of simulated
studies. So a few may be slightly too narrow.

## Where the pilots shaped this plan

The pilots will not be pooled with the scored run or compared with it directly. Its operations and time
limit differ, and so do its questions. The pilots' results were known when these choices were made:

| Choice | How the pilots shaped it |
|---|---|
| Cost and time as headline outcomes | A to E were level on accuracy, while cost and time differed |
| Averaging over models | One model alone gave intervals too wide to be useful |
| Ratio for a typical question | The first idea was a ratio of total spend. Its 99% interval held the right value in only 87% to 99% of simulated studies, because `dev-08` dominates Haiku's cost |
| 5-point margin | Picked as two questions in 40, knowing the likely precision |
| API load as exploratory | F's extra load was already clear |

B as the reference comes from the design of the strategies, though its results were known. **F against C, the clearest gap in
[pilot-hard.md](pilot-hard.md), is not confirmatory**, because that pair was picked after seeing the results.

## Everything else is exploratory

This includes the ten pairs without B, results by model, by category and for answerable questions only, abstention, consistency over
three attempts, p95 time, tokens, cost per correct answer, API load, truncation, limits, distractors, preparation effort
and anything thought of later.

## Decisions

Spencer approved these on 28 December 2026, before any scored run:

| Choice | Decision |
|---|---|
| Smallest accuracy gap that matters | 5 points |
| Smallest cost or time gap that matters | 20% |
| Reference strategy | B, search |
| Headline | The average of the five models |

These defaults were in the same draft, and Spencer did not comment on them:

- API load is exploratory. Making it a fourth confirmatory outcome would add five tests.
- C against D, skill against annotations, is exploratory. It is the spec's matched pair and the lookalike endpoints
  may suit it, so it is the first one to add. A sixth comparison would raise the chance of a false
  difference within each outcome from 5% to 6%.
- Differences use 99% intervals, and an outage is replaced at most three times.

## Changes after approval

All on 28 December 2026, while building the report and before any run on 150 operations. None changes a comparison
or a threshold.

| Change | Reason |
|---|---|
| Averages are taken over models within each question, then over questions | The draft did not give the order. It matters only when a question and model is left out |
| Accuracy intervals are worked out exactly, not by redrawing | The existing method. Only ratios need random redraws |
| A round counts as completed when every attempt in it has a record, even an outage | The draft did not define it |
| "Cannot run a strategy" means that the provider refused every request of every run | The draft did not define it |
| If every question gives exactly the same difference, no label is given | Redrawing cannot show how uncertain that is |
| A distractor that a question needs counts as relevant for that question | `dev-10` is now answered by one. See "Use of the distractors" |

One more change, on 28 December 2026, **after the pilot on 150 operations and before the scored run. It changes what
the time outcome counts, so Spencer should confirm it at gate G3:**

| Change | Reason |
|---|---|
| The wait before retrying a 429 or 5xx is no longer part of a run's time or its 240 seconds. It is reported separately, by strategy and model | The wait grew from 1 second to the provider's `Retry-After`, or 20 seconds without one, because 5 of 11 retries after 1 second were refused too. A wait that long would measure how busy the provider was, not the strategy |

The 20 development questions will be run once on the 150 operations before the scored run. Those results are
exploratory, and must not change the comparisons or thresholds here.
