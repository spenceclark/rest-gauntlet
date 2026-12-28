# Analysis and report

Phase 10, in `src/rest_gauntlet/analysis/`. It turns stored runs into tables. It calls no model or
API, and it never loads the key file: correctness comes from the grades.

```
uv run python -m rest_gauntlet.evaluation grade RUNS/records.jsonl --cases CASES --keys KEYS --out GRADES
uv run python -m rest_gauntlet.analysis RUNS --grades GRADES --cases CASES --models MODELS --out OUT
```

`RUNS` is a directory written by the scheduler. Give several to report on them together, such as the
two pilot stages. Grade all their records into one file first. `--effort effort/log.csv` adds the
effort table. The output is identical for the same input.

`MODELS` is `config/models.toml`, with one `[[model]]` entry per model, holding the `ModelConfig`
fields. It is needed because a run record holds only the
model's key and the name the provider returned, which can differ from the name in the price file.

## Files written

| File | One row for |
|---|---|
| `report.md` | All tables, with gaps and warnings first |
| `cells.csv` | Each model and strategy: every count, median, p95, token total and cost |
| `questions.csv` | Each question, model and strategy: passes and attempts |
| `comparisons.csv` | Each pair of strategies within a model |

`questions.csv` holds case IDs and categories, which show which questions cannot be answered. Keep
the output for the sealed cases private until publication.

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
seed. Tests check it against a list of every possible resample.

`uv run python scripts/check_intervals.py` simulates 10,000 comparisons of 40 questions with no true
difference. The interval contains zero 94.6% of the time. Treating the three attempts as independent
gives 91.8%. The simulation is made up, so the real coverage may differ. With the pilot's 10
questions, treat intervals as rough. When every question gives the same difference, the report
shows no interval, because resampling cannot show how uncertain that result is.

The intervals are not adjusted for the number of comparisons. Five models with 15 pairs each give
75, so a few will exclude zero by chance.
