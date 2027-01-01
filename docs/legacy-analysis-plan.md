# Part 2: analysis plan

**Approved by the owner on 1 January 2027, before any Part 2 run.** The freeze stores this file's hash, and the report
says if it changed afterwards. No pilot result may change a comparison or a threshold. Any change after approval is
listed at the end with its date and reason.

The design is in the [spec](rest-gauntlet-legacy-api-spec.md), and the work in the [plan](legacy-plan.md). The sealed
set is 80 questions in 40 pairs and 39 scenario groups, run in four profiles by two models, three times each: 1,920 runs.

## In short

- **One primary result:** how many points of accuracy are lost from Clean to Enterprise, averaged over both models.
- It is always shown beside the same figure for the **32 focal questions outside the routine stratum**. The other 48
  are controls or routine, so they dilute the first figure by design.
- "Accuracy fell" needs a 95% interval wholly below zero.
- Everything else is exploratory, and labelled so.

## The primary result

Only generated tools (strategy E) count. Averages are taken in this order, with equal weight at each step:

1. the three attempts at a question
2. the two questions of a scenario
3. the two models
4. all scenarios

The result is the Enterprise average minus the Clean average, in percentage points. The report also gives the raw
counts behind it.

**Interval.** The report redraws whole scenario groups within each stratum 10,000 times, with seed 20270101. Each redraw
keeps a group's questions, profiles, models and attempts together, and keeps each stratum's share of the scenarios. The interval is the middle 95% of the redraws. Scenarios that
are not independent share a group.

Each redraw takes one group fewer than the stratum has. Taking as many, which is more usual, gives a variance that is
too small by an eighth when a stratum has eight groups. One stratum has seven, since two of its pairs share a group.

**What it may be called:**

| 95% interval | Wording |
|---|---|
| Wholly below zero | Accuracy fell |
| Wholly above zero | Accuracy rose |
| Includes zero, and is wholly within 5 points of it | No change of more than 5 points, either way |
| Anything else | Not settled. Never "the same" |

The size is always given with the wording. The 5 points are the smallest gap that mattered in Part 1. The first matching row applies.

**Also given for the primary result:** the lowest and highest figure with any one group left out.

## The 32 focal questions

The same calculation on the focal question of each pair in the other four strata. This is fixed now because the
headline is diluted: if the 48 others stay at 97% and these fall to 60%, the headline is 82%. It is shown directly under
the primary result, always with its interval. It does not replace it, and it is not a second test.

## Exploratory results

Intervals are at 95% and are not adjusted for their number, so some will leave out zero by chance.

| Estimate | Calculation |
|---|---|
| Interface, original records | Legacy − Clean |
| Records, original interface | Dirty − Clean |
| Interface, modified records | Enterprise − Dirty |
| Records, legacy interface | Enterprise − Legacy |
| Interaction | (Enterprise − Dirty) − (Legacy − Clean) |

Each is given for both models together and for each alone. The change from Clean to Enterprise is also given for each
role, each stratum, and by what the changed records do to the right answer: nothing, another value, or another
status.

| Also reported | How |
|---|---|
| Flips | Attempts paired by question, model and number, in both directions. Chance alone causes some |
| How attempts ended | Correct answer, clarification or unavailability. Wrong definite answer, unnecessary or wrong abstention, execution failure |
| Guidance, if it is run | C − B and D − B on Enterprise, with DeepSeek. E − B is shown, but it is not an effect of guidance |
| One model against the other | On Enterprise: both right, one alone, neither. A gain is repeatable if one model alone passes the same question at least twice |
| Cost | USD for 1,000 questions and for each correct answer, over attempts that have a score. Research spend is separate, and checked against the journal |
| Time and load | Median and p95 seconds, requests, payload, shortened responses, refusals and limits |
| Traces | Which interface changes each question met, requests refused with a 4xx, and tool arguments that never reached the API |

## Failures and missing attempts

| Event | Treatment |
|---|---|
| Wrong answer, wrong status, bad format, limit reached, or a model error | Fail |
| Outage | Replaced at most three times, and only the replacement counts. Both records are kept |
| Still an outage, or never run | Missing. Never counted as a failure in the main figures |

- **A block** is one attempt at one question by one model, in every profile compared. If any of the four has no
  score, the whole block is left out. So both sides of a difference always have the same attempts.
- If a question has no complete block for one of the models, its whole scenario is left out.
- The report counts the blocks and names the scenarios left out. It also gives the result with every missing attempt
  counted as badly as possible, and as well as possible.
- **A facade fault in any trace must be explained before any result is used.** The report counts them, and does not
  refuse to run.
- **A disputed key** is judged without seeing profiles, models or scores. Both versions are kept, and the estimates are also
  given without the whole pair.
- **No early looks.** Sealed runs are not graded until every attempt has run, or until the study has been stopped for
  good.

## What is kept apart

- **Part 1's figures are never compared with Part 2's.** Clean is the baseline.
- **The replay of Part 1's 40 questions** is development material. It has its own report, with one attempt for each model and no
  pairs. Its results are never pooled with the 80 new questions.
- **Development questions** have a report too. With eight pairs, some strata have one group, which adds no
  uncertainty to an interval. The report says that such an interval is too narrow.

## Reading runs by hand

`report --review N` draws up to N regressions, N improvements and N unchanged controls with a fixed seed, and hides which
model each one was. The reviewer records the first point where the trace shows the run going wrong: discovery, wrong identity, status
or event semantics, missed pages, unit conversion, missing facts, conflicting evidence, a harness fault, unresolved,
or no divergence. A wrong result alone never shows a cause.

## Expected precision

A simulation of the design with 40 separate groups, one for each pair. The sealed set has 39. **All of it is assumed, and none of it is a prediction.** Each of the 32 focal questions
may catch a model. A model that is caught passes 10% of the time on Enterprise. In every other case a pass
has a 97% chance. The stronger model is caught only by questions that also catch the weaker one.

| Chance of a question catching DeepSeek / Sol | True change | 95% of studies give | Typical interval | Interval holds the truth | Interval leaves out zero |
|---|---:|---:|---:|---:|---:|
| 0% / 0% | 0.0 | −2.1 to +2.1 | ±2.1 | 94% | 6% |
| 15% / 5% | −3.5 | −7.1 to 0.0 | ±3.7 | 91% | 44% |
| 30% / 15% | −7.8 | −13.1 to −2.9 | ±4.9 | 93% | 92% |
| 50% / 25% | −13.1 | −19.2 to −7.9 | ±5.5 | 94% | 100% |

- **A fall of about 8 points or more will probably be settled. One of 3 or 4 points is a coin toss.**
- These intervals are slightly too narrow: they held the truth in 91% to 94% of 400 simulated studies, not 95%.

`uv run python -m rest_gauntlet.legacy.analysis.precision` reproduces the table in about a minute.

## What the results can show

They describe scenarios like these, on one fixture, with one set of changes and two models. The questions were
written to meet the changes, so a failure rate here is not one that a real company should expect.

## Commands

```
uv run python -m rest_gauntlet.legacy demo                                          # made-up runs, no credentials
uv run python -m rest_gauntlet.legacy check-cases --cases C --keys K --other DEV    # before any run
uv run python -m rest_gauntlet.legacy grade STUDY --cases C --keys K                # the only step that reads keys
uv run python -m rest_gauntlet.legacy report STUDY --cases C --review 10
```

`check-cases` prints the hash of the questions and keys that the freeze stores, and `grade` refuses any other. It works
offline, so it cannot tell whether an answer is true. Authors and reviewers check that on both copies.

Questions are YAML with a list called `cases`, of `PairedCase`. Keys are YAML with a list called `keys`, of `ProfileKeys`. For the replay,
give Part 1's own question format and keys in the new one.

## Decisions by the owner

All five were approved as proposed on 1 January 2027.

| Choice | Approved |
|---|---|
| Primary result | Clean to Enterprise, all 80 questions, both models equally |
| Shown beside it | The 32 focal questions outside the routine stratum |
| Smallest change that matters | 5 points, as in Part 1 |
| Confidence | 95%, since there is one primary result |
| Redraws for the interval | One group fewer than each stratum has. The spec's plain method takes as many, and is too narrow here |

## Changes after approval

| Date | Change | Reason |
|---|---|---|
| 1 January 2027, before the freeze | The set has 39 scenario groups, not 40. The text now says so in three places | Two pairs are related, so they share a group and are redrawn together. No comparison, threshold or calculation changed. The precision table was not run again |
