# Analysis and report

Phase 10, in `src/rest_gauntlet/analysis/`. It turns stored runs into tables. It calls no model or
API, and it never loads the key file: correctness comes from the grades.

```
uv run python -m rest_gauntlet.evaluation grade RUNS/records.jsonl --cases CASES --keys KEYS --out GRADES
uv run python -m rest_gauntlet.evaluation needed --keys KEYS --out NEEDED
uv run python -m rest_gauntlet.analysis RUNS --grades GRADES --cases CASES --models MODELS --needed NEEDED --out OUT
```

`RUNS` is a directory written by the scheduler. Give several to report on them together, such as the
two pilot stages. Grade all their records into one file first. `--effort effort/log.csv` adds the
effort table. The output is identical for the same input.

`MODELS` is `config/models.toml`, with one `[[model]]` entry per model, holding the `ModelConfig`
fields. It is needed because a run record holds only the
model's key and the name the provider returned, which can differ from the name in the price file.

`NEEDED` lists, by question, the distractor operations on its reference route. The distractor tables count
those as relevant for that question, and are left out when the file is not given.

**For the sealed questions, only the owner of the keys ran `evaluation needed`.** The file names sealed questions
and endpoints, so it stayed in the sealed folder until the runs had finished. It is now
[cases/sealed/needed.json](../cases/sealed/needed.json). Before the run, the owner added other correct routes by
hand and recorded the file's hash with the freeze. Everyone else was told only that the file existed, and its hash.

Grade runs only with the case set they used. The pilots ran on 74 operations, when `dev-10` could not be
answered, so use the cases and keys from commit a25b429 for them. Grading and the report stop if the questions differ from
the ones the schedule recorded. They cannot see a change to a key alone. Leave `dev-10` out of any comparison between 74 and 150 operations.

## Files written

| File | One row for |
|---|---|
| `report.md` | All tables, with gaps and warnings first |
| `cells.csv` | Each model and strategy: every count, median, p95, token total and cost |
| `questions.csv` | Each question, model and strategy: passes and attempts |
| `planned.csv` | Each planned comparison and fixed check from [analysis-plan.md](analysis-plan.md). Accuracy is a share, and cost and time are ratios |
| `comparisons.csv` | Each pair of strategies within a model |
| `distractors.csv` | Each model and strategy: runs and requests by kind of endpoint |

The planned comparisons are confirmatory only for scored questions, and the report says so. They need strategy B.

`questions.csv` holds case IDs and categories, which show which questions cannot be answered. The
output for the scored questions was kept private until they were published in [cases/sealed](../cases/sealed/README.md).

## Rules

| Topic | Rule |
|---|---|
| Outages and missing attempts | Left out of every rate and shown separately. Every other failure counts against the model |
| Replaced outages | Tokens and cost count. Score, latency and load do not |
| p95 | Nearest rank: the smallest value that at least 95% of attempts do not exceed. With fewer than 20, that is the largest |
| Latency and load | All scored attempts, including failed ones. Only the limits table uses passed runs |
| Consistency | Only for questions where every scheduled attempt was scored |
| Unknown tokens or cost | Never counted as 0. A total that leaves some out is marked ≥, and the CSV gives the number of known requests |
| Requests refused with a 4xx or 5xx and no usage | Free, as in the spend ledger |
| Spend | The provider's figure for each request where there is one, otherwise the estimate |
| Cost per correct answer | All spend over passes, and undefined without a pass |
| Interrupted runs | They have no record, so their spend is one total from the journal and is in no model's row |

## Intervals

For each question, the difference is one strategy's pass rate over its repeats, minus the other's.
The bootstrap resamples whole questions, so repeats stay nested and both strategies always see the
same questions. The 95% limits are percentiles of the resampled mean.

The code works out the resampling distribution exactly instead of drawing at random, so there is no
seed. Tests check it against a list of every possible resample. The cost, time and API load ratios are drawn
at random instead, 100,000 times with a fixed seed.

`uv run python scripts/check_intervals.py` simulates 10,000 comparisons of 40 questions with no true
difference. The interval contains zero 94.6% of the time. Treating the three attempts as independent
gives 91.8%. The simulation is made up, so the real coverage may differ. With the pilot's 10
questions, treat intervals as rough. When every question gives the same difference, the report
shows no interval, because resampling cannot show how uncertain that result is.

The intervals are not adjusted for the number of comparisons. Five models with 15 pairs each give
75, so a few will exclude zero by chance.
