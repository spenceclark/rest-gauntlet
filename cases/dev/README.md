# Development cases

Ten questions for tuning and the pilot. Every build thread may read them, so none of these question
patterns may appear in the sealed set.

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
| `dev-build-target-date` | Cannot be answered, `information_unavailable` | What is the target date of build order B? |
| `dev-supplier-distinct-parts` | Spare | How many different parts have ever been ordered from supplier X? |
| `dev-shipments-without-tracking` | Spare | How many of customer X's shipments have no tracking number? |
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

`dev-06` has a shortcut. The `ordering` field on the part's own record already gives the converted
total, so a right answer does not show that the agent converted the packs itself.
