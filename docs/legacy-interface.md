# The legacy API contract

What the Legacy and Enterprise profiles do to the API. The reasons are in [legacy-history.md](legacy-history.md). The code
is in `src/rest_gauntlet/legacy/interface/`.

```
uv run python -m rest_gauntlet.legacy.interface        # prints the legacy OpenAPI document
uv run pytest tests/legacy/interface                   # offline
uv run pytest -m live tests/legacy/interface           # every mapping, against both copies
```

**To write or review questions, use the printed document and not the registry.** `families.py` is the registry. The facade
and the document are both made from it, so they cannot disagree.

## What changes

| | Sales | Warehouse | Production |
|---|---|---|---|
| Operations changed, of 150 | 19 | 17 | 29 |
| Covers | Sales orders, their lines, charges, allocations and shipments, and return orders | Stock items, locations, stock tests and transfer orders | Parts, categories, bills of materials and build orders |
| Names | `accountRef`, `despatchDate`, `podDate` | `consignee`, `bin`, `lot` | `stk`, `oo`, `wip` |
| Tools are called | `account_order_list`, `despatch_get` | `bin_list`, `xfer_list` | `pt_mstr_list`, `wo_det_list` |
| Dates | **DD/MM/YYYY**, in filters and responses | As before | As before |
| Record IDs | Numbers | **Text**, such as `"82"` | Numbers |
| Status | As before | **The code alone.** The label is in the status operations | As before |
| Paging | Limit and offset, as before | **Page number and size, at most 25 rows** | The same as the warehouse |

The other 85 operations are unchanged, apart from records of these three teams inside them.

- **A record looks the same wherever it appears.** Changes belong to schemas, so a stock item inside a return order line
  has the warehouse's names and its text IDs.
- **One company has three names:** `accountRef` in sales, `consignee` in the warehouse, and `supplier` or `customer` where nothing
  changed.
- **Times of day are not changed.** `updatedAt` in sales is still `2026-11-26 10:39`. Only calendar dates are day-first.
- **Null stays null**, and an amount keeps its value and its spelling.

## Silent or visible

A change is silent if a careless answer still looks right.

| Change | Kind | How a model can find out |
|---|---|---|
| Day-first dates | Silent when the day is 12 or lower | Every tool that can return a sales date, also inside another record, says DD/MM/YYYY |
| A page holds 25 rows, whatever was asked for | Silent | The parameter says so. The response gives `page_size` and `total_rows` |
| A page has no link to the next one | Silent | `total_rows` is more than the rows received |
| A long page is cut at the 24,000-character cap, except for the code strategies (F2 and F-all). Page 2 then skips the rows that were cut | Silent if the notice is ignored | The usual notice says that the response was cut. A smaller page is needed |
| A status without its label | Silent if the code is guessed | The description sends the reader to the status operations |
| A custom status: `cond` has the general code and `cond_ext` the exact one | Silent | The description says that the `_ext` code is the exact one |
| A filter under its old name | Silent with generated tools, which drop it. A 400 with B, C and D | The tool's own parameters |
| A new name that could be read as another field, such as one date for another | Silent | The tool's description says what the field holds, such as `despatchDate: shipped` |
| Other new names, text IDs, terse descriptions | Visible | |

**One rule decides which response fields are explained.** If a new name keeps no word of the original, not even shortened, a
parameter or the description of a tool that returns the record says what it holds. This is needed because generated
tools do not show response schemas. Names such as `qty` and `rec_id` are plain enough without it.
The explanation is on the tools for that kind of record. A record inside another one relies on them, and for some names,
such as `accountRef` and `bin`, only the list tool has it, as a filter.

In the original records, 429 of 1,122 sales and shipment dates are also a valid, different date when read month-first.

**The interface alone may not lower scores much.** Every change is documented where a generated tool shows it, because the spec requires
that. It is meant to work together with the modified records. Of Part 1's 40 questions, 28 use at
least one changed operation on their reference route.

## Rules for requests

- A changed operation refuses a parameter that it does not have, with a 400 in InvenTree's own layout. That includes
  the original name. An unchanged operation ignores it, as InvenTree does.
- A date in another format, a page below 1 and an unknown sort key are refused too.
- A page size above 25 is not an error. It gives 25 rows, and the response says so.
- InvenTree's own errors name the public parameter.
- Nothing else is refused that the original accepts, and no request is widened.

## What was checked against the two copies

On 1 January 2027, reading only. Both copies' table fingerprints still match. Every check but the last was run on the
`original` copy and on the `modified` one, and compares the two contracts over the same records.

| Check | Result |
|---|---|
| Every operation with a record, with all optional details, two pages of each list | 141 of 141 give the same records when read back, with every label found again from its code |
| Every filter of the 29 changed lists | The same count and the same first rows |
| Pages: all of them for lists up to 1,000 rows, and first, middle and last of longer ones. The page past the end. The middle page in every sort order | The same rows as in the original contract. No gap or repeat, with the one exception below |
| Every row of 28 of the changed lists, on the `modified` copy | 13,627 rows, no difference |
| Part 1's reference routes, in the new contract | Every one works, to the last row it needs. None takes more than 16 requests, counting those repeated with a smaller page after a cut |

## Known gaps

- **Three faults are InvenTree's own**, and are the same in all four profiles. `has_pricing` on transfer order lines, sorting
  stock counts by `user` and sorting the location tree by `subcategories` give a 500.
- **`/api/part/thumbs/` has no fixed order**, so its pages overlap in the original too. Nothing about orders, stock or
  companies depends on it.
- InvenTree's sort orders were stable in every check. That was observed and is not guaranteed.
- Purchasing is unchanged, but its records can contain a part, which has production's names.
- Operation IDs differ from Part 1's. `operation_ids()` gives the original of each, for the analysis of distractors.

## If the pilot shows too little effect

These fit the same history, were not used, and would need a new version of this contract before the freeze:

1. Leave details such as a part's name out of a list unless they are asked for, which adds a join.
2. Remove convenient filters from an older list, which adds paging.
3. Leave empty fields out of a response instead of sending null. This one weakens evidence, so it needs care.
