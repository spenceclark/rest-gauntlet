# Harder development cases

Ten more development questions, written because the [first ten](../dev/README.md) did not separate the
strategies in the pilot. They are a separate set, so the first ten and their pilot results stay
comparable. The same rules apply: every build thread may read them, and their patterns are reserved in
[templates.txt](../dev/templates.txt).

The questions were chosen from the InvenTree data and API, not from the fact register.

| Case | Asks for | What makes it harder |
|---|---|---|
| `hard-01` | DigiKey orders completed late | No filter compares two dates. The orders do not fit in one response, and two finished exactly on time |
| `hard-02` | Widget Board revision A boards received | Two revisions share the name, and boards come in packs of six |
| `hard-03` | Orders sharing a batch with a faulty unit | The first page shows only one of the two orders, and other products use the same batch code |
| `hard-04` | Delivery date for serial 1453 | Only one unit has this serial number, so there is no need to ask. The shipping date is different |
| `hard-05` | Top three customers for a desk | 166 units to count, and a similar product with a longer name |
| `hard-06` | Average cost per litre of paint | Three pack sizes, and a partly received open order |
| `hard-07` | Value still to ship to a customer | One order is partly shipped, order totals include extra charges, and lost and cancelled orders have unshipped lines |
| `hard-08` | Controllers with a board that once failed a test | Results, boards and assemblies are separate records. Failed boards are also in another product, or in none |
| `hard-09` | Delivery date for serial 1037 | Seven products have this serial number: `ambiguous_identifier` |
| `hard-10` | Delivery date for serial 355 | Shipped, but no delivery date is recorded: `information_unavailable` |

`hard-04`, `hard-09` and `hard-10` have the same wording and differ only in the serial number. Always
answering, or always asking, cannot get more than one of them right. Read them as one group, because one
habit can decide more than one result.

## Check

```
uv run python -m rest_gauntlet.evaluation check --cases cases/dev-hard/cases.yaml --keys cases/dev-hard/keys.yaml
uv run pytest -m live tests/test_dev_hard_cases.py   # needs the fixture, about 30 seconds
```

The live tests check each answer by SQL and through the gateway, as for the first ten. They also work out
19 plausible shortcuts, such as counting packs or reading only the first page, and check that each gives a
wrong answer.
