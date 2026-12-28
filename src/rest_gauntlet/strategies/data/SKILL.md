---
name: inventree-api
description: How the InvenTree API names, links and returns its data.
---

# InvenTree API

- On a purchase order line, `part` is a supplier part ID, not an internal part ID. `internal_part` is the internal part ID. When listing lines, filter with `part` for a supplier part and `base_part` for an internal part.
- When listing purchase orders, `part` takes an internal part ID and `supplier_part` takes a supplier part ID. This differs from purchase order lines, where `part` is a supplier part ID.
- On a supplier price break, `part` is a supplier part ID, both as a field and as a filter. To filter price breaks by internal part ID, use `base_part`.
- `part` is an internal part ID on supplier parts, stock items, sales order lines and sales order allocations. On a stock item, the supplier part ID is in `supplier_part`.
- On sales order allocations, transfer order allocations and return order lines, `item` is a stock item ID, not a part ID. A return order line has no part ID field of its own. Its part is the part of that stock item.
- Part names, IPNs, serial numbers and batch codes are not unique. The same serial number or batch code can appear on stock of different parts, and an IPN can be empty. Only `pk` identifies one record.
- On a purchase order line, `quantity` and `received` count supplier packs, and `purchase_price` is the price of one pack. Multiply a quantity by the supplier part's `pack_quantity_native` to get units of the internal part.
- A part's `ordering` is the quantity still to be received on open purchase orders, in units of the internal part. A supplier part's `on_order` is the same kind of quantity but counts supplier packs.
- A supplier price break's `price` is for one supplier pack. Divide it by the supplier part's `pack_quantity_native` to get the price per unit of the internal part.
- Listing stock items returns every record by default, including stock that was sold, used up, installed in another item or is still being built. `in_stock=true` keeps only items that are on hand: quantity above zero, not assigned to a customer or sales order, not installed, consumed or in production, with an available status, and not in a location marked `exclude_from_stock`.
- Stock counts as in stock only with one of four statuses: OK, Attention needed, Damaged or Returned. Stock that is Destroyed, Rejected, Lost or Quarantined does not count.
- A part's `in_stock` covers only stock of that exact part. `variant_stock` covers stock of all its variants, at any depth. `total_in_stock` is the sum of the two. The `has_stock` filter uses `in_stock`, so it ignores variant stock.
- In part records, `unallocated_stock` is `total_in_stock` minus the part's own allocations to build orders and sales orders, and never below zero. It includes variant stock but does not subtract allocations of variants or allocations to transfer orders. The part requirements endpoint has a field with the same name that also subtracts allocations of variants, so the two can differ.
- The stock filter `allocated=true` matches items with any allocation record, including allocations that were already shipped. The stock item field `allocated` is the quantity still allocated, so it can be 0 on items that match the filter.
- The part filter `low_stock=true` compares `total_in_stock`, which includes variants, with `minimum_stock`. Parts whose `minimum_stock` is 0 have no minimum set and never match.
- Filtering stock items by `part` includes stock of the part's variants unless you send `include_variants=false`. Filtering sales, return or transfer orders, or sales order allocations, by `part` leaves variants out unless you send `include_variants=true`. The parameter has no effect without `part`.
- When listing parts, `variant_of` returns only direct variants of a part. `ancestor` returns variants at every depth. Neither returns the part itself.
- Filtering stock items by `location`, or parts by `category`, includes everything in the locations or categories below it. Send `cascade=false` for direct contents only.
- To find stock items with no location, or parts with no category, send `null` as the value together with `cascade=false`. Without `cascade=false`, a `null` value is ignored and everything is returned. The same happens with a location or category ID that does not exist.
- When listing stock locations or part categories, `parent` returns only direct children. Add `cascade=true` for every level below. This default is the opposite of the one for filtering stock items by location or parts by category.
- A category's `part_count` and a location's `items` include everything in the levels below. `subcategories` and `sublocations` also count every level. `items` counts stock item records, not quantity, and includes records that are not in stock.
- A record can have a custom status. Its `status_text` is then the custom label, `status_custom_key` is the custom code, and `status` is the built-in code that the custom one is based on. The status endpoint for each record type lists its codes and labels.
- When listing orders or stock items, `status` with a built-in code leaves out records that have a custom status based on it. Send the custom code to find those. On order lines, `order_status` works the other way: it matches the built-in code, so it includes orders with a custom status, and a custom code finds nothing.
- Status code 20 means something different for each order type: Placed for purchase orders, Shipped for sales orders, In Progress for return orders and Issued for transfer orders. A sales order in progress has code 15.
- `outstanding=true` returns open orders. Pending and On Hold orders are open, and so are Placed purchase orders, In Progress and Shipped sales orders, In Progress return orders and Issued transfer orders. A Shipped sales order stays open until it is Complete.
- When listing purchase order lines, `received=true` returns lines received in full. `received=false` returns lines not received in full, but only on open orders. It leaves out unreceived lines of cancelled, lost, returned or complete orders.
- Order date filters that end in `_before` or `_after` leave out the date you send. To include a date, send the day after it to `_before`, or the day before it to `_after`.
- Sales orders have no completion date field. Their `completed_before` and `completed_after` filters use `shipment_date`. Purchase orders use `complete_date`.
- An order line's `discount` is a percentage. On purchase order lines, `purchase_price` is the price of one before the discount, and `total_price` is quantity times price after it. On sales order lines, `sale_price` is also before the discount.
- An order's `total_price` includes its extra lines, such as freight or fees, as well as its regular lines, after discounts. `line_items` and `completed_lines` count regular lines only. Extra lines have their own list endpoints.
- On a sales order line, `allocated` is all stock ever allocated to the line. Stock stays in it after it is shipped, so `allocated` and `shipped` overlap. Lines for virtual parts never have an allocation, even when shipped. The quantity left to ship is `quantity` minus `shipped`.
- A sales order shipment has been sent only if `shipment_date` is set, and delivered only if `delivery_date` is set. `allocated_items` is the number of allocation records in the shipment, not the quantity of stock.
- `search` finds partial matches, ignores case, and needs every word to match. The company filter `name` and the supplier part filter `SKU` need the whole value with the same case.
- List endpoints return an object with `count` and `results` when `limit` is 1 or more. `count` is the number of all matching records, not only those on the page. Without `limit`, or with `limit=0`, the response is a plain array of every match and `offset` is ignored.
