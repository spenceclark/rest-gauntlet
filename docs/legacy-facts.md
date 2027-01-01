# Part 2's fact register

`src/rest_gauntlet/legacy/facts/data/facts.yaml` holds the 63 facts that strategies C and D share in Part 2. C gets them as a skill in
its prompt and D as annotations on the legacy OpenAPI document, so the two differ only in form. The layout of a fact, and how
the two forms are made, are as in [Part 1's register](facts.md), whose files are not used or changed.

```
uv run python -m rest_gauntlet.legacy.facts            # after an edit: lock it, and write C's and D's files again
uv run pytest tests/legacy/facts                       # offline
uv run pytest -m live tests/legacy/facts               # every fact, against the modified copy. Reads only
```

The runner loads `skill_strategy()` and `overlay_strategy()` from `rest_gauntlet.legacy.facts`. The lock, `facts.sha256`, is the hash of the
register. Any change to it means that C and D must both be run again.

**If you write or review sealed questions, do not read the register**, or this page, so that no question is fitted to a fact.

## Where the facts come from

| Group | Facts | Source |
|---|---:|---|
| What the three teams did to the API | 6 | [legacy-interface.md](legacy-interface.md) and [legacy-history.md](legacy-history.md) |
| What the merger did to the records | 10 | [legacy-history.md](legacy-history.md) |
| What was true before and still is, in the new names | 47 | InvenTree's source, as in Part 1. Two cite the history |

They were written without opening any question, key, result or pilot, of Part 1 or Part 2. Whoever wrote them had read the recipe's
description and the published causes of Part 1's failures that [legacy-plan.md](legacy-plan.md) repeats. No fact was added for either, and the
wording comes from the documents in the table.

Part 1's 48 facts were each translated, rewritten or dropped. These say something different now:

| Part 1's fact | Here |
|---|---|
| `shipment-fields` said that a shipment is delivered only if it has a delivery date | `delivery-dates`: no date means that none was recorded. The count of allocation records is a fact of its own |
| `custom-statuses` covered stock | Orders only. `codes-without-labels` covers stock and transfers |
| `list-paging` covered every list | Only lists that take `limit`. `numbered-pages` covers the others |
| `price-breaks-per-pack` was about the price | Also about the quantity |

## How they are checked

Each fact has a test of the same name, in `tests/legacy/facts/probes_*.py`, run on the **Enterprise** profile, because C and D run only there.
It compares the legacy API's responses with SQL or with each other, on data that would tell the fact from its opposite. The facade
had no fault in any of them.

Some tests allow for exceptions, or cover less than the sentence:

| Fact | Limit |
|---|---|
| `part-consignments` | One order's dispatch date is not that of its last despatch. The fact says "normally" |
| `purchase-lines-count-packs` | Four of the demo's own old receipts were booked into stock as packs. None that the merger changed was |
| `price-breaks-per-pack` | A break from one piece became a break from one pack, so its quantity did not scale |
| `in-stock-definition` | No location has `exclude_from_stock` set, as in Part 1 |
| `build-quantities`, `exchange-rates` | The exceptions in [facts.md](facts.md) |

## What was left out

The register has no record IDs, names, counts or other values from the records, and no advice for a question.

| Candidate | Reason |
|---|---|
| That people use "order value", "what we sold" and "how much do we have" in two ways | It says what people mean and not what the API holds, so no test can show it. It would also come close to telling the model which questions to send back. The facts say what each field counts |
| Whether to add up a customer's two accounts | A question can mean either. The facts say that both exist and what links them |
| A changed operation refuses a parameter that it does not have, and an unchanged one ignores it | Belongs to no field, so it could not reach D |
| The response cap, and what it does to the next page | Part of the benchmark |
| Units on a return that were not received | A cause of Part 1's failures, so adding it would use results. The operation's own description covers it |
| Everything that [facts.md](facts.md) left out | The same reasons |

## Size

The skill is 16,869 characters, against 12,082 in Part 1, and is in the prompt of every C run. So C can cost more for each run than Part 1's
figure in the plan. The pilot will show by how much.
