# The 40 scored questions

These are the questions that the [report](../../docs/benchmark-report.md) is about. They were kept out of this
repository, and away from the sessions that built and ran the strategies, until every run had finished.

**They are now public, so later models may have seen them in training.** A new score on them is not
comparable with the report unless you know that the model has not.

| File | Holds |
|---|---|
| [cases.yaml](cases.yaml) | The questions and answer formats, as they were run |
| [keys.yaml](keys.yaml) | The frozen answers, with SQL and reference routes, exactly as hashed before the scored run |
| [keys-corrected.yaml](keys-corrected.yaml) | The same with the answer to `s18` corrected. **The report's main results use this file** |
| [needed.json](needed.json) | The added endpoints that a correct route may use, by question. The analysis does not count those as distractors |

Never load a key file in a process that serves an agent. [docs/cases.md](../../docs/cases.md) explains the format
and the scoring.

## Check that they were fixed before the run

[sealed.sha256](../sealed.sha256) covers the questions and the frozen keys together.
[sealed-needed.sha256](../sealed-needed.sha256) covers `needed.json`.

```
uv run python -m rest_gauntlet.evaluation check --cases cases/sealed/cases.yaml --keys cases/sealed/keys.yaml
sha256sum cases/sealed/needed.json    # in PowerShell: Get-FileHash cases/sealed/needed.json
git log --format="%h %cI %s" -- cases/sealed.sha256 cases/sealed-needed.sha256
```

The first command hashes the content, not the layout, so its result differs from `sha256sum` on the files. It
must print the hash in `sealed.sha256`:

```
40 cases, sha256 d42c0bfd3ecff56a08018f12098238118c87dc3954dbb9232acf1cdc94b91a86
```

The final hashes were merged on GitHub in pull request 8 on 28 December 2026 at 16:19 UTC. By the run records, the
first scored run started at 16:30 UTC. Those records are not published, so that time is our statement. The hash
changed three times before then, as questions were replaced or reworded, and not since.

The corrected set gives a different hash, as it should:
`a309006286572572b144f03b889b6a8e96a5296883acd5782605c1bb0353d8f4`.

## What changed: s18

> Which units came back on return order RMA-0002, and on which sales order was each originally sold?

- **Frozen answer:** serial numbers 25 and 33, both sold on SO0006.
- **Corrected answer:** serial number 25 only. The return order lists both units, but only 25 has a received date.
  Unit 33 is still recorded with the customer.
- **Why it was missed:** the SQL and the API route both counted the units listed, so they agreed with each other.
- **When:** after the results were seen. All 90 scored runs on it changed: 75 passes became failures and 15
  failures became passes. The report gives results with the frozen key, with the corrected key and without `s18`.

Nothing else differs between the two key files. No run was repeated for this.

## What did not change: s25

> Add up the ordered quantities on every line of all Hoshizora Design Studio's sales orders with the status
> Complete. What is the total?

- **The key, 373,** counts the lines for goods.
- **A literal reading of "every line", 382,** also counts nine extra-charge lines, such as freight.

Of 102 runs, 99 answered 373 and 3 answered 382. The key was kept, and the report shows the effect of the other
reading.

## Other things to know

- **Four questions should not be answered as asked:** `s37` to `s40`. Three need clarification, and for one the API
  does not hold the information.
- **The answers belong to the pinned demo data** in [fixture/lock.json](../../fixture/lock.json). Later versions of
  that data may give others.
- **The names, addresses and orders are InvenTree's demo data,** not real customers.
- `reference_seconds` is how long the reference route took on the computer that ran the benchmark.
