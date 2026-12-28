# Integration gate G1

Run on 28 December 2026 against the pinned fixture. Everything the gate asks for passes, with the
differences below recorded. No paid model was called: a scripted agent stood in for the model, at
the provider's HTTP interface.

## Run it again

```
uv run python fixture/fixture.py reset   # start or restore the fixture
uv run pytest -m live                    # the live checks, about 30 seconds
```

A plain `uv run pytest` leaves the live checks out. It runs the same chain over the stub API.

## What was checked

| Check | Result |
|---|---|
| Scripted runs through fixture, gateway, run loop, scheduler and evaluator | 10 runs and 2 replaced outages. 9 graded correct, and the 1 deliberate wrong answer graded wrong |
| Regrading the `records.jsonl` those runs wrote | Same scores the second time. Only the replacements are scored |
| Smoke answers against SQL | All 5 match |
| Manifest paths against the gateway's scope | All 150 allowed, and every other path in the schema refused |
| Schema exported from the fixture's build against the reduced spec | Same 150 operations, with every path and parameter identical. 42 small differences in components |
| One live response for each operation against the reduced spec | 141 return 200, nine of them with an empty list. The details of those nine lists have no record to test. 128 fit the spec, apart from decimals. This covers up to 100 rows of each list and one record for each detail path, with default parameters |
| Fixture data after the tests | Unchanged |

## Schema differences

None affects which operations or parameters exist, so the reduced spec stays as it is.

- **Integer bounds (36).** The published schema was exported from SQLite, and the fixture uses
  PostgreSQL.
- **Custom statuses (3).** The dataset adds build status 125, "Pending Approval", and stock status
  150, "Incoming goods inspection". The spec does not list them.
- **One generated name (3).** `Status2a7Enum` is called `StockItemStatusEnum`, with the same values.

Do not compare with the live `/api/schema/`. InvenTree leaves optional fields, such as
`part_detail`, out of the schema it serves over HTTP, so it shows many differences that are not
real. The test uses InvenTree's own export command instead.

**Never run that test, or any `manage.py` command, while a benchmark is running.** Starting it puts the server in
maintenance for a moment, and other requests then get a 503. Three repeats each caused three. Without it, 1,709
requests caused none.

## Responses that do not match the spec

These are candidates for the fact register in Phase 7. Each still needs its second source.

- Prices and other decimals are documented as strings, but often arrive as JSON numbers.
- `limit` is documented as required on list endpoints, but the server accepts requests without it.
  The purchase order list then comes back as a bare array, not a page with `count` and `results`.
- `location` can be null in sales order and build allocations, and `IPN` can be null in the part list.
- Transfer orders leave `items` and `sublocations` out of their location details.
- Content types leave out `features`.
- A feature flag's `state` is a boolean, not a string.
- Transfer order lines leave out `available_variant_stock`.
- `next` and `previous` can be null in a stock item's serial numbers.
- With `template_detail` on, stock test results leave `results` out of the template. This came from a
  one-off pass over five rows with the optional detail flags on, which the live test does not repeat.

## Response cap and case design

The gateway shortens a response over the shared cap of 24,000 characters. It drops whole items from the
end of the longest list, so what is left is valid JSON. It then adds one key at the front:

```json
{"response_incomplete":"This response was too long, so it is incomplete: `results` has only the first 16 of the 100 items the API sent. ...","count":4853,"next":"...","results":[...]}
```

- The rest of the message says to make smaller requests, and that other fields ignore the missing
  items. It is the same for every endpoint and strategy, and names no parameters.
- Every other field is as the API sent it, including `count` and `next`.
- A bare list goes under a key, `items`. A body that is not JSON keeps its start, under `text`. If not
  even one item fits, only the message is sent.

Before 28 December 2026, after the pilots, the cap cut the text at 24,000 characters, which left invalid
JSON. The pilot results are from that version.

These are the average numbers of default rows that fit:

| List | Rows in total | Rows that fit in one response |
|---|---:|---:|
| `/api/stock/` | 4,853 | 16 |
| `/api/part/` | 477 | 20 |
| `/api/order/so/` | 245 | 17 |
| `/api/order/po/` | 179 | 18 |
| `/api/order/so/shipment/` | 270 | 11 |
| `/api/order/po-line/` | 628 | 38 |

Reading all stock items would take about 300 requests, and a run may make 100. With the generic GET
tool, a run is also held to 80 tool calls, or about 1,280 stock items. Cases have to be
answerable with filters, so check each reference route against the cap as well as the request limit.
