# Fact register

`src/rest_gauntlet/facts/data/facts.yaml` holds the domain knowledge that strategies C and D share.
C gets it as prose and D as annotations, so the two differ only in form.

```python
from rest_gauntlet.facts import check_parity, load_facts

register = load_facts()  # fails if the file was edited without being locked again
check_parity(register, skill_ids, overlay_ids)  # fails unless both use every fact ID
```

## What a fact holds

| Field | Use |
|---|---|
| `id` | Links C and D to the same fact. The model never sees it |
| `statement` | The whole fact, for C |
| `source` | A file in the pinned InvenTree checkout and an exact quote from it |
| `verification` | What the behaviour test compares |
| `affects` | The parameters and schema properties the fact is about, each with a `note` for D |

An ID field also has a `semantic_type`: `InternalPartId`, `SupplierPartId` or `StockItemId`.
`Affected.locations()` expands an entry to single locations, and `Location.find()` returns the
node in the reduced spec.

## How facts are checked

Every fact has two supports: the quoted source, and a test of the same name in
`tests/test_facts_live.py`. The test compares API responses with SQL or with each other, and needs
data that would tell the fact from its opposite. Run them against the fixture:

```
uv run pytest -m live tests/test_facts_live.py
```

The default test run checks the lock, that every location is in the reduced spec, and that every
fact has a behaviour test.

One clause has only the source behind it: no location in the dataset has `exclude_from_stock` set,
so the test cannot show that such stock is left out.

## Changing a fact

Edit the file, run the live tests, then lock it with `uv run python -m rest_gauntlet.facts`. After
scored runs start, a change means that C and D must both be run again.

## What was left out

The register has no record IDs, names, counts or other values from the dataset, and nothing written
for a particular question. These candidates were dropped or narrowed:

| Candidate | Reason |
|---|---|
| Received stock is priced per unit, not per pack | Older stock in the dataset keeps the pack price |
| Currency of an order with a blank `order_currency` | Three purchase orders do not follow the rule in the source |
| `total_price` of an order with several currencies | Depends on stored exchange rates, so the fact covers one currency only in its test |
| `include_variants` on purchase order lines and transfer allocations | The dataset has nothing that shows a difference |
| `item` filter on sales order allocations | The server rejects the ID of stock that was already shipped |
| A part's purchase cost range as proof of pack prices | The server's range did not equal line price divided by pack size for every part. The line total is used instead |
| Unknown parameters and unknown `ordering` values are ignored | Belongs to no field in the spec, so it could not reach D |
| Decimals arrive as numbers although the spec says strings | Obvious from any response |
| Detail fields that need an undocumented parameter | The parameter is not in the reduced spec, so D has nowhere to put it |
| `overdue`, `expired` and `stale` | The answer changes with the date |
| `min_date` and `max_date` | They match a mix of date columns |
| Response size cap and request limits | Part of the benchmark, not of InvenTree |
