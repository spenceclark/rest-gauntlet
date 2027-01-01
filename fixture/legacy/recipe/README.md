# The modified records

[recipe.sql](../recipe.sql) turns the pinned snapshot into the records of the Dirty and Enterprise profiles. The story
behind it is in [legacy-history.md](../../../docs/legacy-history.md).

**If you write or review sealed questions, stop here.** You may read the history, but not the recipe or this page.

```
uv run python -m rest_gauntlet.legacy build modified   # applies the recipe. About 30 seconds
uv run python fixture/legacy/recipe/record.py          # only after an intended change. Rewrites lock.json
uv run pytest -m live tests/legacy/records             # checks every change through the API
```

## The changes

**Silent** means that the obvious request returns a normal, plausible answer, and only another field or endpoint shows
that it is incomplete. **Visible** means that the obvious request shows the complication, such as two matches.

| Change | Family | Kind | What the obvious request shows | Where the evidence is |
|---|---|---|---|---|
| `split-accounts` | Companies | Silent | One match for the customer's name, with only its orders since 2026 | `tax_id`, which company `search` covers. A note on the current account names the other |
| `sister-companies` | Companies | Visible | Two matches for the name, both active | Their tax IDs differ |
| `reentered-orders` | Orders | Silent | One order for the customer's reference: a cancelled one, with other quantities | Its description names the order that replaced it |
| `part-consignments` | Orders | Silent | One shipment for a tracking number | The order's list of shipments |
| `delivery-dates` | Orders | Silent | A sent shipment with no delivery date | For some, a note on the sales order. For the rest there is none, so the answer is unavailable |
| `closed-short` | Orders | Silent | A Complete order and its ordered quantity | `shipped` or `received` on the line, and `completed_lines` on the order |
| `purchase-packs` | Purchasing | Silent | A line's quantity and price, which are for packs | The supplier part's `pack_quantity_native` |
| `shared-skus` | Purchasing | Visible | Two supplier parts for one SKU | Supplier, pack size, currency and exchange rates |
| `depot-rooms` | Stock | Visible | Two rooms with one name | `pathstring` |
| `quarantine` | Stock | Silent | Items in their location with a quantity | `status`, `in_stock`, and the part's `in_stock` total |

Changes to companies and purchasing sit on families whose API the legacy contract leaves alone. Changes to sales orders and
stock sit on families that it alters. So record changes can be tested with and without an interface change.

## How rows are chosen

- A seeded hash of a stable attribute picks them: an order's reference, a customer's tax ID, a SKU, or a stock item's
  part, batch and ID. Neither Part 1's questions nor its results were read for this.
- Each sales order falls in one of 100 buckets, and the four changes to sales orders use separate buckets. So no order has two of them. An
  order can also belong to a split account or a sister company.
- Every new row has an explicit ID above the existing ones and a fixed time, 30 November 2026 at 09:00 UTC.

## Coverage and controls

Totals come from `coverage` in [lock.json](../lock.json), which `record.py` works out by comparing the two copies and not from the recipe.

| Change | Touched | Unaffected controls |
|---|---|---|
| `split-accounts` | 5 of 15 customers, 45 of 245 sales orders | The demo's five customers with no tax ID, and two others |
| `sister-companies` | 3 of 15 customers, 23 of 245 sales orders | The same |
| `reentered-orders` | 15 orders, each with a new cancelled one | Orders in the other buckets |
| `part-consignments` | 27 orders | The same |
| `delivery-dates` | 37 of 270 shipments, with a note on 15 orders | The same, and every dispatch date |
| `closed-short` | 31 of 781 sales lines and 41 of 628 purchase lines | Other lines, and all supplied quantities |
| `purchase-packs` | 92 of 780 supplier parts | Parts bought by the piece. The pack size does not change units, order totals, prices per unit or the units at which a price break starts |
| `shared-skus` | 34 new supplier parts | SKUs with one supplier |
| `depot-rooms` | 124 of 4,853 stock items | Stock in rooms with a unique name |
| `quarantine` | 233 stock items | Allocated, sold, installed and used stock, which is never chosen |

The records of parts, categories, bills of materials, build orders, transfer orders, return orders, parameters, prices per part and
users are the same in both copies, and so are all reference lists. **Stock totals shown with them are not**, because the server
counts them from the stock: a part's `in_stock`, for example, falls when its stock goes into quarantine.

`DIFFERENT` in `tests/legacy/records/test_changes_live.py` names every field that differs in any list of the API. A live
test compares all the lists and fails if that is not exact.

## What must hold

The recipe ends with checks, and any failure undoes all of it. They cover InvenTree's own rules that the database does not
enforce: a contact and an address belong to the order's customer, shipped quantities match the allocations that were sent,
packs are whole, and order totals match their lines.

Four purchase orders in the demo have no total that matches their lines. They were left alone.

**Stored prices needed no change.** InvenTree keeps price ranges for each part. Its own code gives the same purchase, supplier and
sale ranges on both copies for all 477 parts, checked on 1 January 2027 without saving.

## Choices made because of a rule or a contradiction

| Considered | Decision |
|---|---|
| New supplier prices outside a part's price range | Not used. They would change stored prices, and those of every assembly above |
| Stock allocated twice beyond its quantity | Not used. InvenTree refuses it |
| Completed orders with lines that are not complete | Used. InvenTree lets a user complete an order with open lines |
| Audit log entries for orders on another account | Rewritten, because the log would otherwise contradict the order's customer |
| Audit log entries with the customer reference of an order entered again | The reference is blanked or removed. One entry recorded nothing else, so it was deleted |
| Order lines with an audit entry, which states their quantity | Never closed short |
| Audit entries that give a purchase line in pieces, or a stock item's former status or room | Left. They were true when written |
| `updated_at` and `updated` on existing records | Left, as a bulk load would |
