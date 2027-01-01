# Running Part 2

How `pilot`, `freeze` and `run` work, in `src/rest_gauntlet/legacy/runs.py` and the `run_*.py` files next to it. The plan is in
[legacy-plan.md](legacy-plan.md). Each run uses Part 1's loop, limits, retries and records, described in [run-loop.md](run-loop.md).

```
uv run python -m rest_gauntlet.legacy pilot preflight-1 --preflight --cases tests/data/smoke-cases.yaml --case smoke-ipn
uv run python -m rest_gauntlet.legacy pilot pilot-1 --cases FILE
uv run python -m rest_gauntlet.legacy pilot replay-2 --tokens-a-minute sol-6.2=1000000 --cases FILE
uv run python -m rest_gauntlet.legacy freeze scored --tokens-a-minute sol-6.2=1000000 --cases FILE --sealed-sha256 HASH --review FILE --from pilot-1 --from replay-2
uv run python -m rest_gauntlet.legacy run scored --cases FILE
```

The first argument names a study. A study has one schedule, and giving the same command again resumes it. The defaults are
DeepSeek V4.1 Flash and GPT-6.2 Sol, generated tools, four runs at a time, and one attempt for `pilot` or three for `freeze`.
With these, the studies above have 8, 128, 280 and 1,920 runs. The replay's file is named in
[legacy-replay.md](legacy-replay.md).

**Any study much longer than the pilot needs `--tokens-a-minute`.** The account used here may send GPT-6.2 Sol 1,000,000 tokens a minute, and cached
tokens count. Without spacing, `replay-1` stopped on 1 January 2027 after 159 runs and 20 outages. With it, the same schedule
finished with no outage, in 25 minutes. It cannot be added when a study is resumed.

Paid commands need both fixture copies, the legacy contract and `fixture/legacy/lock.json`. They refuse to start from CI.

## Options

| Option | Use |
|---|---|
| `--status` | Progress, cost, outages and facade faults. Names no question, and is safe during a run |
| `--stop` | Lets the runs in progress finish. Resume with the first command |
| `--replace-outages` | Runs recorded outages again and nothing else, at most three times each. What is still an outage then is missing |
| `--ceiling USD` | A lower limit for this study alone |
| `--guided` (`pilot`, `freeze`) | Adds B, C and D on Enterprise with DeepSeek: 720 more runs in the scored study. C and D are refused until `legacy/facts.py` exists, because Part 1's describe the original names |
| `--tokens-a-minute sol-6.2=N` | Spaces out one model's requests to stay under its provider's limit |
| `--exposure` (`pilot`) | A table of what each question met in each profile, from the traces |

## The cap

`config/legacy.toml` holds the cap for every Part 2 model run together, $50. All studies write to one journal,
`~/.rest-gauntlet/legacy/spend.jsonl`, and each request reserves its worst possible cost there before it is sent. **Never delete that
file**, because the cap is only as good as the journal. Its lock lets one study run at a time.

Near the cap the study stops early rather than late, because a reservation counts every byte of a request as a token.

## Order

Within an attempt, each question is a block that holds all four profiles for both models. For each model and each kind of question,
every profile is equally often first, second, third and last, and equally often follows each other profile. A new attempt at a
question starts with another profile. The two questions of a scenario are kept apart.

## What must not change

`study.json` holds the schedule, the options and a hash of each input: questions, pairs, limits, both API documents, both sets of
records, models, prices, the Python version and the code. A resume that differs is refused, and names what changed. The
code hash leaves out grading and reporting: `case_checks.py`, `grading.py`, `report.py`, `demo.py` and `legacy/analysis/`.

Clean and Dirty always share an API document, and Clean and Legacy share records, because each profile takes both from one
place. A study is refused if the two documents, or the two sets of records, are the same.

Both fixture copies are checked against their fingerprints before the first run and after the last, in a separate process, since
that needs the database passwords.

## The freeze

Sealed questions run only after `freeze`. That depends on the questions and not on the command, so `pilot` refuses them too.
Part 1's scored questions are public, so exact copies of those count as development material.

`freeze` refuses uncommitted changes, a missing pilot review or analysis plan, and a forecast that passes the cap. It never opens a
key. It writes `freeze.json`, with hashes of the questions, the sealed set, the analysis plan and the reviews, the commit, the budget,
the forecast and the model versions seen in the pilots. `run` takes every option from it. A freeze is never replaced, and
raising the cap afterwards does not raise the frozen budget.

An arm that no pilot ran needs `--assume deepseek-v4.1-flash/C=0.0025`, in USD for one run.

## Why a study stops

| Reason | What to do |
|---|---|
| `finished` | Replace any outages, then grade |
| `requested` | Resume when ready |
| `provider_failures` | One model failed five times in a row. Fix the cause, then resume |
| `spend_ceiling` | Report what is missing. The interrupted runs are recorded as outages |
| `facade_fault` | Our translation failed, so that run may be unfair. Look at the trace first. A fix changes the code, so it needs a new study |

## Files

| In `studies/<study>/` | Contents |
|---|---|
| `study.json`, `freeze.json` | See above |
| `starts.jsonl` | Each start and stop: commit, reason, total spent, and whether the fixture was as recorded |
| `<profile>/manifest.json`, `records.jsonl` | As in Part 1, for one profile |
| `<profile>/traces.jsonl` | One line for each record, with its requests before and after translation |

In the journal, `run` is `<study>/<record_id>`. A run that was interrupted has a cost there, and no record.

Everything here is private until the runs are finished. `--status` and the log of a sealed run show no question, and the log also
leaves out the profile and the error.
