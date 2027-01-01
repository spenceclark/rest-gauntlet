"""The registry: what each team did to its part of the API. The reasons are in legacy-history.md.

Purchasing, companies and everything else are not here, because nobody changed them.
"""

from .registry import Family, Op, Pages

SALES = Family(
    id="sales",
    camel_case=True,
    day_first=True,
    schemas=(
        "SalesOrder",
        "SalesOrderLineItem",
        "SalesOrderExtraLine",
        "SalesOrderAllocation",
        "SalesOrderShipment",
        "ReturnOrder",
        "ReturnOrderLineItem",
        "ReturnOrderExtraLine",
    ),
    names={
        "customer": "accountRef",
        "customer_detail": "accountDetail",
        "customer_reference": "accountOrderNo",
        "reference": "orderNo",
        "creation_date": "enteredDate",
        "created_after": "enteredAfter",
        "created_before": "enteredBefore",
        "issue_date": "releasedDate",
        "target_date": "promisedDate",
        "has_target_date": "hasPromisedDate",
        "target_date_after": "promisedAfter",
        "target_date_before": "promisedBefore",
        "shipment_date": "despatchDate",
        "delivery_date": "podDate",
        "received_date": "bookedInDate",
        "shipment": "despatch",
        "shipment_detail": "despatchDetail",
        "shipments_count": "despatchCount",
        "completed_shipments_count": "despatchesSent",
        "line_items": "lineCount",
        "completed_lines": "linesDone",
        "allocated_lines": "linesReserved",
        "total_price": "orderTotal",
        "quantity": "qty",
        "allocated": "qtyReserved",
        "shipped": "qtyDespatched",
        "sale_price": "unitPrice",
        "sale_price_currency": "unitPriceCurrency",
        "price": "unitPrice",
        "price_currency": "unitPriceCurrency",
        "item": "stockItem",
        "item_detail": "stockItemDetail",
        "serial": "serialNo",
    },
    exceptions={
        "SalesOrderLineItem": {"reference": "lineRef"},
        "SalesOrderExtraLine": {"reference": "lineRef", "total_price": "lineTotal"},
        "ReturnOrderLineItem": {"reference": "lineRef"},
        "ReturnOrderExtraLine": {"reference": "lineRef", "total_price": "lineTotal"},
        "SalesOrderShipment": {"reference": "despatchNo"},
    },
    filters={
        "allocated": "isReserved",
        "completed": "isComplete",
        "shipped": "isDespatched",
        "delivered": "isDelivered",
        "received": "isBookedIn",
        "assigned_to_shipment": "hasDespatch",
    },
    descriptions={
        "customer": "Account ID",
        "customer_detail": "Include the account",
        "order": "Order ID",
        "item": "Stock item ID",
        "line": "Order line ID",
        "part": "Part ID",
        "shipment": "Despatch ID",
        "shipped": "Has a despatch date",
        "delivered": "Has a POD date",
        "received": "Has a booked-in date",
        "outcome": "Outcome code",
    },
    meanings={
        "creation_date": "created",
        "issue_date": "issued",
        "target_date": "target date",
        "shipment_date": "shipped",
        "customer_reference": "the account's own order number",
        "completed_shipments_count": "shipments completed",
        "allocated": "allocated",
        "shipped": "shipped",
    },
    operations={
        "order_so_list": Op(
            "account_order_list",
            "Account orders.",
            "account name, accountOrderNo, description, project code and orderNo",
        ),
        "order_so_retrieve": Op("account_order_get", "One account order."),
        "order_so_line_list": Op(
            "account_order_line_list", "Goods on account orders.", "part name, qty and lineRef"
        ),
        "order_so_line_retrieve": Op("account_order_line_get", "One goods line."),
        "order_so_extra_line_list": Op(
            "account_order_charge_list",
            "Charges on account orders, apart from goods.",
            "description, notes, qty and lineRef",
        ),
        "order_so_extra_line_retrieve": Op("account_order_charge_get", "One charge line."),
        "order_so_allocation_list": Op(
            "account_movement_list",
            "Account movements: stock reserved for order lines, and its despatch.",
            "batch, part IPN, part name, serialNo, account name and orderNo",
        ),
        "order_so_allocation_retrieve": Op("account_movement_get", "One account movement."),
        "order_so_shipment_list": Op(
            "despatch_list",
            "Despatches of account orders. podDate is the proof of delivery."
            " despatchNo: shipment number.",
            "invoiceNumber, orderNo, despatchNo and trackingNumber",
        ),
        "order_so_shipment_retrieve": Op(
            "despatch_get",
            "One despatch. podDate is the proof of delivery. despatchNo: shipment number.",
        ),
        "order_so_status_retrieve": Op("account_order_status", "Status codes of account orders."),
        "order_ro_list": Op(
            "account_return_list",
            "Returns from accounts.",
            "account name, accountOrderNo, description, project code and orderNo",
        ),
        "order_ro_retrieve": Op("account_return_get", "One return from an account."),
        "order_ro_line_list": Op(
            "account_return_line_list",
            "Units on returns. bookedInDate is when the unit reached us.",
            "part description, part name, serialNo and lineRef",
        ),
        "order_ro_line_retrieve": Op(
            "account_return_line_get",
            "One unit on a return. bookedInDate is when the unit reached us.",
        ),
        "order_ro_extra_line_list": Op(
            "account_return_charge_list",
            "Charges on returns.",
            "description, notes, qty and lineRef",
        ),
        "order_ro_extra_line_retrieve": Op("account_return_charge_get", "One charge on a return."),
        "order_ro_status_retrieve": Op("account_return_status", "Status codes of returns."),
        "order_ro_line_status_retrieve": Op(
            "account_return_line_status", "Outcome codes of units on returns."
        ),
    },
)

# A screenful. Most rows then fit under the response cap. Stock items and parts with all their
# details still need a smaller page, as they did before.
PAGES = Pages(
    page="page", size="page_size", total="total_rows", rows="results", default=25, most=25
)

WAREHOUSE = Family(
    id="warehouse",
    pages=PAGES,
    coded={
        "status_text": (
            "A stock or transfer status is a code alone, which the status operations explain. An"
            " _ext code, if set, is the exact one."
        )
    },
    schemas=(
        "StockItem",
        "StockItemTestResult",
        "StockItemSerialNumbers",
        "Location",
        "LocationBrief",
        "LocationTree",
        "StockLocationType",
        "StockLocationTypeBrief",
        "TransferOrder",
        "TransferOrderLineItem",
        "TransferOrderAllocation",
    ),
    text_ids=frozenset(
        {
            *("pk", "part", "location", "customer", "belongs_to", "build", "consumed_by"),
            *("parent", "purchase_order", "sales_order", "supplier_part", "project_code"),
            *("owner", "effective_owner", "location_type", "stock_item", "template", "user"),
            *("item", "line", "order", "take_from", "destination", "contact", "address"),
            "responsible",
        }
    ),
    names={
        "pk": "rec_id",
        "customer": "consignee",
        "quantity": "qty",
        "allocated": "committed",
        "in_stock": "countable",
        "batch": "lot",
        "location": "bin",
        "location_detail": "bin_detail",
        "location_path": "bin_path",
        "belongs_to": "fitted_in",
        "consumed_by": "used_by_build",
        "consumed_by_detail": "used_by_build_detail",
        "expiry_date": "use_by",
        "expiry_after": "use_by_after",
        "expiry_before": "use_by_before",
        "stocktake_date": "counted",
        "stocktake_after": "counted_after",
        "stocktake_before": "counted_before",
        "purchase_price": "unit_cost",
        "purchase_price_currency": "unit_cost_currency",
        "purchase_order_reference": "purchase_order_no",
        "sales_order_reference": "sales_order_no",
        "status": "cond",
        "status_custom_key": "cond_ext",
        "pathstring": "full_path",
        "items": "item_count",
        "reference": "xfer_no",
        "take_from": "from_bin",
        "take_from_detail": "from_bin_detail",
        "destination": "to_bin",
        "destination_detail": "to_bin_detail",
        "item": "stock_item",
        "item_detail": "stock_item_detail",
        "transferred": "moved",
        "result": "passed",
        "value": "reading",
    },
    exceptions={
        "StockItem": {"parent": "split_from"},
        "TransferOrder": {"status": "state", "status_custom_key": "state_ext"},
        "TransferOrderLineItem": {"reference": "line_ref"},
    },
    filters={
        "allocated": "is_committed",
        "batch_regex": "lot_regex",
        "has_batch": "has_lot",
        "installed": "is_fitted",
        "min_stock": "min_qty",
        "max_stock": "max_qty",
        "sent_to_customer": "sent_to_consignee",
        "has_purchase_price": "has_unit_cost",
        "has_stocktake": "has_counted",
    },
    descriptions={
        "customer": "Company ID of the consignee",
        "company": "Company ID, as a supplier or a manufacturer",
        "in_stock": "Counts as in stock",
        "batch": "Lot (case insensitive)",
        "batch_regex": "Lot (regex)",
        "has_batch": "Has a lot",
        "location": "Bin ID, or the literal 'null'",
        "location_detail": "Include the bin",
        "cascade": "Include the bins inside it",
        "item": "Stock item ID",
        "stocktake_after": "Counted after",
        "stocktake_before": "Counted before",
        "has_stocktake": "Has been counted",
        "expiry_after": "Use-by date after",
        "expiry_before": "Use-by date before",
        "has_purchase_price": "Has a unit cost",
        "status": "Status code",
        "belongs_to": "ID of the stock item that it is fitted in",
        "installed": "Fitted in another stock item",
        "sent_to_customer": "Sent to a consignee",
        "result": "Passed",
    },
    meanings={
        "expiry_date": "expiry date",
        "stocktake_date": "date of the last stocktake",
        "purchase_price": "purchase price per unit or pack",
        "parent": "parent stock item",
        "consumed_by": "build order that consumed it",
        "allocated": "allocated",
        "transferred": "transferred",
        "destination": "destination",
        "value": "test output value",
    },
    operations={
        "stock_list": Op(
            "stock_list",
            "Stock items.",
            "lot, bin name, part IPN, part description, part name, project code, serial, SKU, MPN,"
            " manufacturer name, supplier name and tags",
        ),
        "stock_retrieve": Op("stock_get", "One stock item."),
        "stock_serial_numbers_retrieve": Op(
            "stock_neighbours", "The stock items with the next and previous serial numbers."
        ),
        "stock_status_retrieve": Op("stock_cond_codes", "Status codes of stock items."),
        "stock_location_list": Op("bin_list", "Bins.", "description, name, full_path and tags"),
        "stock_location_retrieve": Op("bin_get", "One bin."),
        "stock_location_tree_list": Op("bin_tree", "Bins as a tree.", "description and name"),
        "stock_location_type_list": Op("bin_type_list", "Types of bin.", "description and name"),
        "stock_location_type_retrieve": Op("bin_type_get", "One type of bin."),
        "stock_test_list": Op("stock_test_list", "Test results of stock items."),
        "stock_test_retrieve": Op("stock_test_get", "One test result."),
        "order_transfer_order_list": Op(
            "xfer_list", "Transfers between bins.", "description, project code and xfer_no"
        ),
        "order_transfer_order_retrieve": Op("xfer_get", "One transfer between bins."),
        "order_transfer_order_line_list": Op(
            "xfer_line_list", "Lines of transfers.", "part name, qty and line_ref"
        ),
        "order_transfer_order_line_retrieve": Op("xfer_line_get", "One line of a transfer."),
        "order_transfer_order_allocation_list": Op(
            "xfer_alloc_list",
            "Stock items committed to transfers.",
            "lot, part IPN, part name, serial and xfer_no",
        ),
        "order_transfer_order_allocation_retrieve": Op(
            "xfer_alloc_get", "One stock item committed to a transfer."
        ),
    },
)

_PART = (
    " stk: on hand, stk_all: with variants, free: stk_all less reserved, oo: on order,"
    " wip: being made, res_so and res_wo: reserved for sales and works orders."
)
_BOM = " asm: assembly, comp: component, qty_per: of comp in one asm."

PRODUCTION = Family(
    id="production",
    pages=PAGES,
    schemas=(
        "Part",
        "PartBrief",
        "PartRelation",
        "PartRequirements",
        "PartBomValidate",
        "PartSerialNumber",
        "PartStocktake",
        "PartTestTemplate",
        "PartThumb",
        "PartThumbSerializerUpdate",
        "Category",
        "CategoryTree",
        "CategoryParameterTemplate",
        "BomItem",
        "BomItemSubstitute",
        "Build",
        "BuildBrief",
        "BuildItem",
        "BuildLine",
    ),
    names={
        "in_stock": "stk",
        "total_stock": "stk_all",
        "total_in_stock": "stk_all",
        "variant_stock": "stk_var",
        "external_stock": "stk_ext",
        "stock_item_count": "stk_recs",
        "unallocated_stock": "free",
        "ordering": "oo",
        "on_order": "oo",
        "building": "wip",
        "in_production": "wip",
        "scheduled_to_build": "sched",
        "allocated_to_sales_orders": "res_so",
        "allocated_to_build_orders": "res_wo",
        "required_for_sales_orders": "req_so",
        "required_for_build_orders": "req_wo",
        "minimum_stock": "min_stk",
        "maximum_stock": "max_stk",
        "available_stock": "avail",
        "available_substitute_stock": "avail_sub",
        "available_variant_stock": "avail_var",
        "can_build": "can_make",
        "category": "cat",
        "category_detail": "cat_detail",
        "category_name": "cat_name",
        "category_path": "cat_path",
        "part_count": "parts",
        "subcategories": "subcats",
        "quantity": "qty",
        "item_count": "recs",
        "creation_date": "entered",
        "completion_date": "finished",
        "completed": "qty_done",
        "target_date": "due",
        "sub_part": "comp",
        "sub_part_detail": "comp_detail",
        "build": "wo",
        "build_detail": "wo_detail",
        "build_line": "wo_line",
        "build_reference": "wo_no",
        "allocated": "res",
        "consumed": "used",
    },
    exceptions={
        "BomItem": {"part": "asm", "part_detail": "asm_detail", "quantity": "qty_per"},
        "Build": {"reference": "wo_no"},
        "BuildBrief": {"reference": "wo_no"},
    },
    filters={
        # These keep the names that the fields lost.
        "ordering": "ordering",
        "on_order": "on_order",
        "unallocated_stock": "unallocated_stock",
        "available_stock": "available_stock",
        "can_build": "can_build",
        "allocated": "allocated",
        "consumed": "consumed",
        "sub_part_active": "comp_active",
        "sub_part_assembly": "comp_assembly",
        "sub_part_testable": "comp_testable",
        "sub_part_trackable": "comp_trackable",
        "sub_part_virtual": "comp_virtual",
        "created_after": "entered_after",
        "created_before": "entered_before",
        "target_date_after": "due_after",
        "target_date_before": "due_before",
        "has_target_date": "has_due",
        "completed_after": "finished_after",
        "completed_before": "finished_before",
    },
    descriptions={"build": "Works order ID", "build_line": "Works order line ID"},
    meanings={
        "creation_date": "created",
        "target_date": "target date for completion",
        "completion_date": "completed",
        "on_order": "on order",
        "building": "being made",
        "in_production": "being made",
        "stock_item_count": "number of stock items",
        "item_count": "number of stock items",
        "build_reference": "works order number",
    },
    operations={
        "part_list": Op(
            "pt_mstr_list",
            "Item master." + _PART,
            "IPN, cat name, description, keywords, MPN, name, revision, SKU and tags",
        ),
        "part_retrieve": Op("pt_mstr_get", "Item master, one." + _PART),
        "part_requirements_retrieve": Op(
            "pt_demand_get",
            "Supply and demand of one item and its variants together. stk_all: on hand, free: not"
            " reserved, oo: on order, wip: being made, req_so and req_wo: required for sales and"
            " works orders, res_so and res_wo: reserved for them.",
        ),
        "part_serial_numbers_retrieve": Op("pt_serial_get", "Last and next serial of an item."),
        "part_bom_validate_retrieve": Op("ps_check_get", "Whether an item's structure is checked."),
        "part_category_list": Op(
            "pt_cat_list", "Item categories.", "description, name and pathstring"
        ),
        "part_category_retrieve": Op("pt_cat_get", "Item category, one."),
        "part_category_tree_list": Op(
            "pt_cat_tree", "Item categories as a tree.", "description and name"
        ),
        "part_category_parameters_list": Op("pt_cat_param_list", "Parameters set by category."),
        "part_category_parameters_retrieve": Op(
            "pt_cat_param_get", "Parameter set by category, one."
        ),
        "part_related_list": Op("pt_rel_list", "Related items.", "the names of both items"),
        "part_related_retrieve": Op("pt_rel_get", "Related items, one pair."),
        "part_stocktake_list": Op(
            "pt_count_hist_list", "Past counts of items, by date. Not the quantity now."
        ),
        "part_stocktake_retrieve": Op("pt_count_hist_get", "Past count, one."),
        "part_test_template_list": Op(
            "pt_test_list", "Tests defined for items. Not results.", "description and test_name"
        ),
        "part_test_template_retrieve": Op("pt_test_get", "Test definition, one."),
        "part_thumbs_list": Op(
            "pt_image_list",
            "Item images.",
            "IPN, cat name, description, keywords, name and revision",
        ),
        "part_thumbs_retrieve": Op("pt_image_get", "Item image, one."),
        "bom_list": Op(
            "ps_mstr_list",
            "Product structures." + _BOM,
            "IPN, description, keywords, name and revision of asm and comp, cat of comp,"
            " and reference",
        ),
        "bom_retrieve": Op("ps_mstr_get", "Product structure line, one." + _BOM),
        "bom_substitute_list": Op("ps_sub_list", "Substitutes in product structures."),
        "bom_substitute_retrieve": Op("ps_sub_get", "Substitute, one."),
        "build_list": Op(
            "wo_mstr_list",
            "Works orders. qty: to make, qty_done: made.",
            "part IPN, part description, part name, priority, project code, wo_no and title",
        ),
        "build_retrieve": Op("wo_mstr_get", "Works order, one. qty: to make, qty_done: made."),
        "build_line_list": Op(
            "wo_det_list",
            "Components that works orders need. res: reserved, used: consumed.",
            "reference, and IPN, description and name of comp",
        ),
        "build_line_retrieve": Op(
            "wo_det_get", "Component that a works order needs, one. res: reserved, used: consumed."
        ),
        "build_item_list": Op(
            "wo_issue_list",
            "Stock items reserved for works orders.",
            "reference, part IPN, part name and SKU",
        ),
        "build_item_retrieve": Op("wo_issue_get", "Stock item reserved for a works order, one."),
        "build_status_retrieve": Op("wo_status", "Status codes of works orders."),
    },
)

FAMILIES = (SALES, WAREHOUSE, PRODUCTION)
