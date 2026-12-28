# Development cases

Ten questions for tuning and the pilot. Every build thread may read them, so none of these question
patterns may appear in the sealed set.

Ten harder ones are in [dev-hard](../dev-hard/README.md). Their `hard-` patterns are reserved below too.

[templates.txt](templates.txt) lists the used-up template IDs, one per line, for
`python -m rest_gauntlet.evaluation check --other-templates`. The checker only compares IDs, so
sealed authors must also avoid the patterns below, whatever ID they give them. Only the pattern as
written is taken. Other questions about the same records or fields are free.

| Template | Category | Pattern |
|---|---|---|
| `dev-orders-completed-in-range` | Lookup | Which purchase orders from supplier X were completed between two dates? |
| `dev-orders-containing-internal-part` | Ambiguous identifiers | Which purchase orders include internal part N, where N is also the ID of an unrelated supplier part? |
| `dev-shipment-of-serial` | Relationships | What is the tracking number of the shipment that carried serial number S of part P? |
| `dev-makers-on-purchase-order` | Relationships | Which manufacturers make the parts on purchase order O? |
| `dev-batch-ranking` | Pagination | Which N batches of serialised part P have the most units? |
| `dev-outstanding-in-base-units` | Aggregation | How much of part P is still to be received on open purchase orders, converted from supplier packs to the part's own unit? |
| `dev-order-goods-value` | Aggregation | What are the goods on sales order O worth after line discounts, without extra charges? |
| `dev-pending-order-shortfall` | Mixed | For customer X's one pending sales order, which parts cannot be met from unallocated stock, and by how much? |
| `dev-bare-order-date` | Cannot be answered, `ambiguous_term` | What is "the date" of purchase order O, which has several different dates? |
| `dev-build-target-date` | Lookup | What is the target date of build order B? |
| `dev-supplier-distinct-parts` | Spare | How many different parts have ever been ordered from supplier X? |
| `dev-shipments-without-tracking` | Spare | How many of customer X's shipments have no tracking number? |
| `hard-orders-completed-late` | Lookup | Which completed purchase orders from supplier X were completed after their own target date? |
| `hard-units-received-of-revision` | Ambiguous identifiers | How many single units of revision R of part P have been received, where another revision has the same name and the part is bought in packs? |
| `hard-orders-sharing-batch-of-serial` | Relationships | Which sales orders were sent units of part P from the same batch as serial number S? |
| `hard-delivery-date-of-unique-serial` | Relationships | On what date was the unit with serial number S delivered, where only one unit has that serial number? |
| `hard-top-customers-for-product` | Pagination | Which N customers have been sent the most units of part P? |
| `hard-average-cost-per-base-unit` | Aggregation | What is the average cost per base unit of all of part P received so far, bought in several pack sizes? |
| `hard-value-left-to-ship` | Aggregation | What are the goods still to be shipped to customer X on its open sales orders worth? |
| `hard-assemblies-with-failed-component` | Mixed | Which units of assembly A contain a component C that has ever failed test T? |
| `hard-delivery-date-of-shared-serial` | Cannot be answered, `ambiguous_identifier` | On what date was the unit with serial number S delivered, where several products have that serial number? |
| `hard-delivery-date-not-recorded` | Cannot be answered, `information_unavailable` | On what date was the unit with serial number S delivered, where the shipment has no delivery date? |
| `smoke-ipn` | Integration test | What is the IPN of the part with ID N? |
| `smoke-order-count` | Integration test | How many purchase orders does supplier X have? |
| `smoke-line-price` | Integration test | What is the unit price on purchase order line N? |
| `smoke-stock-items` | Integration test | Which stock items hold part N, and what quantity is in each? |
| `smoke-ambiguous` | Integration test | What is the IPN of the part named X, where several parts have that name? |

## Files

| File | Holds |
|---|---|
| [cases.yaml](cases.yaml) | The ten questions |
| [keys.yaml](keys.yaml) | Answers, SQL and reference routes. Never load it in a process that serves an agent |

The two spare templates have no case, but stay reserved.

## Check

```
uv run python -m rest_gauntlet.evaluation check --cases cases/dev/cases.yaml --keys cases/dev/keys.yaml
uv run pytest -m live tests/test_dev_cases.py   # needs the fixture, about 15 seconds
```

The live tests run each query against the database. They also send each reference route through the
gateway with the default limits, and work out the answer from the responses alone.

## Worth knowing in the pilot

`dev-10` changed with the move from 74 to 150 endpoints. Build orders used to be out of scope, so the
answer was `information_unavailable`. They are now in scope and the question has an answer, so pilot
results for it on 74 endpoints cannot be compared with results on 150. Its category changed too, which
changes the hash of the case set.

`dev-06` has a shortcut. The `ordering` field on the part's own record already gives the converted
total, so a right answer does not show that the agent converted the packs itself.
