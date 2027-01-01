# How the system got this way

The business history behind Part 2's legacy API and modified records. It is fiction, written for the
[Part 2 experiment](rest-gauntlet-legacy-api-spec.md) over InvenTree's demo data. Everything it says about the records
is true in the modified fixture copy, and everything it says about the API is the brief for the legacy contract.

It is written as an experienced employee would tell it. It names no record, and gives no count or answer. It says
where a term has more than one meaning in use, but does not choose between them.

## The story

| When | What happened |
|---|---|
| Until 2021 | One inventory system and one team. Every resource follows the same conventions |
| 2022 to 2024 | Three teams extend the API separately: sales, warehouse and production. Each picks its own names and formats, and integrations come to depend on them. Purchasing and the company register stay on the original conventions |
| 2025 | The business agrees to buy a competitor. Both keep trading, each with its own order software and its own purchasing system |
| Early 2026 | The two sets of books are joined. Customers that both firms served have an account from each |
| During 2026 | The competitor's purchasing records, its depot and part of its shipping history are loaded in bulk |
| Late 2026 | The old software is switched off. What was not carried over by then is gone |

Nobody rewrote the API, because too much depended on it. Nobody cleaned the records either, because each one was
correct by the rules of the system that it came from.

## What each team did to the API

These are conventions for whole families of resources. The exact names belong to the legacy contract and its
documentation, not to this page.

| Family | Who ran it | Convention |
|---|---|---|
| Sales orders, their lines, allocations and shipments, and return orders | Sales | Speaks of *accounts*, not customers. Writes calendar dates in the day-first style of its old order forms. Kept the original offset and limit paging |
| Stock items, locations, stock tests and transfer orders | Warehouse | Has its own word for the company that holds an item. Sends record IDs as text, because its scanners did. Pages by page number and page size, counting from one. Shows a status as its code alone and leaves the label to the status endpoints |
| Parts, categories, bills of materials and build orders | Production | Terse operation names and descriptions from an older generation. Uses the same paging as the warehouse |
| Purchase orders, supplier parts, price breaks, companies, contacts and addresses | Purchasing | Unchanged |
| Everything else | Nobody in particular | Unchanged |

Three consequences:

- **One company, several names.** The same company ID appears under a different field name in each family. The ID
  itself is the same everywhere, apart from being text in the warehouse's records.
- **Two ways to page.** Both reach every record. Neither tells you that the other exists.
- **Two ways to write a date.** A day-first date with a low day number also looks like a valid month-first date.
  Dates are still dates and amounts are still amounts: no value lost precision, and a missing value is still missing.

## What the merger did to the records

### Customer accounts

Both firms had sold to some of the same customers. When the books were joined, each such customer kept **two company
records**. One is the account in use now. The other is the account under which its older orders were placed.

- The older account is inactive. It carries the short code that the competitor's software used in place of a name, so a
  search for the customer's usual name does not return it.
- The two have the **same tax ID**, which is what makes them one legal entity. A note on the account in use also says
  which account holds the older orders.
- Orders, shipped stock, contacts and addresses stayed with the account that they belonged to. Neither account shows
  the other's orders.

Some customers also have a **sister company** with almost the same name. It is a separate legal entity, with its own tax ID
and its own orders, and it is active. A similar name does not show that two records are one customer, and a different name
does not show that they are two.

### Orders that were entered again

The competitor's software could not change an order after it was issued. Staff cancelled the order and entered it
again. Both came across:

- The cancelled order has the customer's own reference, and its description names the order that replaced it. Its
  lines are the goods as first ordered, so its quantities and total differ from the replacement's.
- The replacement has the goods, the shipments and the later history. Its customer reference is blank, because the
  form for entering an order again did not ask for one.

A customer who quotes their own reference is therefore quoting the cancelled order.

### Part consignments

The competitor sent some orders in parts, and recorded each part as its own shipment. An order has one dispatch date of its own,
which is normally the date of its last shipment. A tracking number or an invoice number identifies one shipment, not an order.

### Delivery dates

Dispatch dates came across complete. Delivery dates did not, because the carriers' confirmations were kept in
another program.

- Some shipments were sent and have **no delivery date**. That means that no delivery was recorded in that field. It
  does not mean that the goods did not arrive, and the dispatch date is not a substitute.
- For some of them, a clerk copied the carrier's confirmation into a **note on the sales order**. For the rest, no date
  was kept anywhere.

### Orders closed short

Both firms could close an order before all of it had been supplied. The order is then Complete, and its status says nothing of
the shortfall. The line shows it: the quantity shipped or received is lower than the quantity ordered. An order's total price is for the
quantity ordered.

People here use "order value" and "what we sold" for both the ordered and the supplied quantity. Neither is official.

### Purchasing in packs

The competitor bought many components by the pack, and we had bought the same ones by the piece. The supplier parts concerned now
have a pack size, and **their purchase order lines and price breaks count packs**. A line's quantity, its quantity received
and its price are all per pack. Stock is still counted in pieces.

### A second set of supplier parts

The competitor's purchasing system used a wholesaler that resells other distributors' goods under **the distributors' own
SKUs**. The same SKU now belongs to supplier parts of two suppliers. Their pack sizes, currencies and prices
differ, so an SKU alone does not identify an offer. Exchange rates are available from the API.

### The depot

The competitor's depot came with its stock. It has rooms with **the same names as rooms at our own site**, and only the full
location path tells them apart.

Some stock was also put in **quarantine** until it could be inspected. It is still in its location with its quantity,
but it does not count as in stock. People use "how much do we have" both for what is on the shelf and for what may be used.

## What did not change

- No record of a part, category, bill of materials, build order, transfer order or return order was changed in the merger.
  But the stock totals that are shown with parts, bill of materials lines, build order lines, transfer order lines and sales
  order lines are counted from the stock, so quarantine lowers them.
- Many customers, suppliers, orders, shipments and stock items were not involved, and their records are as they were.
- **The audit log is not a full history of the merger.** The bulk loads wrote to the database directly, so the log has no entry for
  them. Its older entries show what was true when they were written. The current record is the one to rely on.
- Each of the original demo's own oddities is still there, in both copies.

## Notes for the legacy contract

For whoever builds and tests the interface. These are the values to expect in the modified copy:

- A shipment that was sent can have a null delivery date. Customer reference can be blank. Shipment references are text.
- Location names, contact names and supplier SKUs are not unique, and one company's name can contain another's.
- A purchase order line's quantity can be small beside the stock that it became. Prices per pack can be large.
- A Complete order can have lines that are not complete.
- New records have IDs above the existing ones, and some sales order references are far outside the usual sequence.

The families above are chosen so that the two kinds of change cross:

| | Records unchanged | Records modified |
|---|---|---|
| **Interface unchanged** | Contacts of uninvolved companies, project codes, purchases by the piece | Accounts, packs, shared SKUs, purchase orders closed short |
| **Interface changed** | Parts, bills of materials and build orders, apart from their stock totals. Uninvolved sales orders and stock | Orders entered again, part consignments, delivery dates, the depot, quarantine |
