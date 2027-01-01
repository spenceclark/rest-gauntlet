-- The modified records of Part 2, version 1. What each change is for: recipe/README.md.
--
-- `legacy build modified` runs this once on a fresh restore, inside one transaction, before the copy is
-- sealed. Rows are chosen by a seeded hash of attributes that do not change. Nothing here reads the clock, a random
-- number or a sequence, so every build gives the same rows.

SET LOCAL TIME ZONE 'UTC';

-- 0 to 99, from the seed and a stable text. Session-local, so the copy does not keep it.
CREATE FUNCTION pg_temp.pick(text) RETURNS int LANGUAGE sql IMMUTABLE AS
$$ SELECT (('x' || substr(md5('rest-gauntlet-part-2:' || $1), 1, 8))::bit(32)::bigint % 100)::int $$;

-- As many digits as asked for, also from the seed.
CREATE FUNCTION pg_temp.digits(text, int) RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT lpad((('x' || substr(md5('rest-gauntlet-part-2:digits:' || $1), 1, 12))::bit(48)::bigint
    % (10 ^ $2)::bigint)::text, $2, '0') $$;

CREATE TEMP TABLE instant ON COMMIT DROP AS SELECT timestamptz '2026-11-30 09:00:00+00' AS loaded;

-- Customers with a tax ID on record. The demo's "Customer A" to "Customer E" have none, and stay as controls.
CREATE TEMP TABLE registered ON COMMIT DROP AS
SELECT *, row_number() OVER (ORDER BY md5('rest-gauntlet-part-2:account:' || tax_id)) AS rank
FROM company_company WHERE is_customer AND tax_id <> '';

-- One bucket for each of their sales orders, so that no order gets two of the order changes.
CREATE TEMP TABLE bucket ON COMMIT DROP AS
SELECT o.id AS order_id, pg_temp.pick('order:' || o.reference) AS n
FROM order_salesorder o JOIN registered r ON r.id = o.customer_id;

---------------------------------------------------------------------------------------------------
-- change: split-accounts, sister-companies
-- Five customers get a second, inactive record that holds their orders from before 2026. Three more get a
-- separate company with almost the same name, which holds some of their later finished orders.

CREATE TEMP TABLE account ON COMMIT DROP AS
SELECT id AS old_id, rank, rank <= 5 AS split,
    (SELECT max(id) FROM company_company) + rank AS new_id,
    CASE WHEN rank <= 5
        THEN (SELECT string_agg(upper(left(word, 1)), '' ORDER BY i)
              FROM regexp_split_to_table(name, '[^[:alpha:]]+') WITH ORDINALITY AS w(word, i))
            || '-' || pg_temp.digits('account:' || tax_id, 4)
        ELSE name || ' International' END AS new_name
FROM registered WHERE rank <= 8;

INSERT INTO company_company (id, name, description, website, phone, email, contact, link, image, is_customer,
    is_supplier, is_manufacturer, currency, metadata, active, tax_id, is_internal)
SELECT a.new_id, a.new_name,
    CASE WHEN split THEN 'Customer account from the former order system' ELSE c.description END,
    '', CASE WHEN split THEN c.phone ELSE '' END, '', '', '', '', true, false, false, c.currency, '{}', NOT split,
    CASE WHEN split THEN c.tax_id ELSE 'REG ' || pg_temp.digits('sister:' || c.tax_id, 9) END, false
FROM account a JOIN company_company c ON c.id = a.old_id;

INSERT INTO common_note (id, metadata, updated, model_id, title, description, content, model_type_id,
    template, updated_by_id, "primary")
SELECT (SELECT max(id) FROM common_note) + rank, '{}', loaded, old_id, 'Account history', '',
    'Same legal entity as account ' || new_name || ', which holds the orders placed before 2026.',
    (SELECT id FROM django_content_type WHERE app_label = 'company' AND model = 'company'),
    false, NULL, true
FROM account, instant WHERE split;

CREATE TEMP TABLE moved ON COMMIT DROP AS
SELECT o.id AS order_id, a.old_id, a.new_id, a.new_name
FROM order_salesorder o JOIN account a ON a.old_id = o.customer_id
WHERE CASE WHEN a.split THEN o.creation_date < '2026-01-01'
    ELSE o.creation_date >= '2025-07-01' AND o.status = 30 AND pg_temp.pick('sister:' || o.reference) < 40 END;

-- An order's contact and address must belong to its customer, so the new company gets its own copies.
CREATE TEMP TABLE contact_copy ON COMMIT DROP AS
SELECT used.*, (SELECT max(id) FROM company_contact) + row_number() OVER (ORDER BY new_id, old) AS new
FROM (SELECT new_id, o.contact_id AS old FROM moved m JOIN order_salesorder o ON o.id = m.order_id
      UNION SELECT new_id, s.contact_id FROM moved m JOIN order_salesordershipment s USING (order_id)) used
WHERE old IS NOT NULL;
INSERT INTO company_contact (id, name, phone, email, role, company_id, metadata)
SELECT x.new, name, phone, email, role, x.new_id, '{}'
FROM contact_copy x JOIN company_contact c ON c.id = x.old;

CREATE TEMP TABLE address_copy ON COMMIT DROP AS
SELECT used.*, (SELECT max(id) FROM company_address) + row_number() OVER (ORDER BY new_id, old) AS new
FROM (SELECT new_id, o.address_id AS old FROM moved m JOIN order_salesorder o ON o.id = m.order_id
      UNION SELECT new_id, s.shipment_address_id FROM moved m JOIN order_salesordershipment s USING (order_id)
     ) used
WHERE old IS NOT NULL;
INSERT INTO company_address (id, title, "primary", line1, line2, postal_code, postal_city, province,
    country, shipping_notes, internal_shipping_notes, link, company_id, email, phone)
SELECT x.new, title, x.new = min(x.new) OVER (PARTITION BY x.new_id), line1, line2, postal_code, postal_city,
    province, country, shipping_notes, internal_shipping_notes, link, x.new_id, email, phone
FROM address_copy x JOIN company_address a ON a.id = x.old;

UPDATE order_salesordershipment s SET
    contact_id = (SELECT new FROM contact_copy x WHERE x.old = s.contact_id AND x.new_id = m.new_id),
    shipment_address_id =
        (SELECT new FROM address_copy x WHERE x.old = s.shipment_address_id AND x.new_id = m.new_id)
FROM moved m WHERE m.order_id = s.order_id;
UPDATE stock_stockitem s SET customer_id = m.new_id
FROM moved m WHERE m.order_id = s.sales_order_id AND s.customer_id = m.old_id;
UPDATE order_salesorder o SET
    customer_id = m.new_id,
    contact_id = (SELECT new FROM contact_copy x WHERE x.old = o.contact_id AND x.new_id = m.new_id),
    address_id = (SELECT new FROM address_copy x WHERE x.old = o.address_id AND x.new_id = m.new_id)
FROM moved m WHERE m.order_id = o.id;

-- The orders always belonged to these accounts, so the log of their creation has to say so too.
CREATE TEMP TABLE order_log ON COMMIT DROP AS
SELECT a.id, a.object_pk::int AS order_id FROM audit_auditlogentry a
JOIN django_content_type t ON t.id = a.content_type_id AND t.app_label = 'order' AND t.model = 'salesorder';
UPDATE audit_auditlogentry a SET
    object_repr = o.reference || ' - ' || m.new_name,
    changes = a.changes
        || CASE WHEN a.changes ? 'customer'
            THEN jsonb_build_object('customer', jsonb_build_array(a.changes->'customer'->0, m.new_id))
            ELSE '{}' END
        || CASE WHEN a.changes ? 'contact' THEN jsonb_build_object('contact', jsonb_build_array(
            (SELECT new FROM contact_copy x
             WHERE to_jsonb(x.old) = a.changes->'contact'->0 AND x.new_id = m.new_id),
            (SELECT new FROM contact_copy x
             WHERE to_jsonb(x.old) = a.changes->'contact'->1 AND x.new_id = m.new_id))) ELSE '{}' END
        || CASE WHEN a.changes ? 'address' THEN jsonb_build_object('address', jsonb_build_array(
            (SELECT new FROM address_copy x
             WHERE to_jsonb(x.old) = a.changes->'address'->0 AND x.new_id = m.new_id),
            (SELECT new FROM address_copy x
             WHERE to_jsonb(x.old) = a.changes->'address'->1 AND x.new_id = m.new_id))) ELSE '{}' END
FROM order_log l JOIN moved m USING (order_id) JOIN order_salesorder o ON o.id = m.order_id
WHERE l.id = a.id;
-- Entries for an order's lines and shipments also name its customer.
UPDATE audit_auditlogentry a SET object_repr =
    replace(a.object_repr, o.reference || ' - ' || c.name, o.reference || ' - ' || m.new_name)
FROM moved m JOIN order_salesorder o ON o.id = m.order_id JOIN company_company c ON c.id = m.old_id,
    django_content_type t
WHERE t.id = a.content_type_id AND t.app_label = 'order'
    AND t.model IN ('salesorderlineitem', 'salesorderextraline', 'salesordershipment')
    AND position(o.reference || ' - ' || c.name IN a.object_repr) > 0;

---------------------------------------------------------------------------------------------------
-- change: reentered-orders
-- A finished order gets a cancelled predecessor, which keeps the customer's reference and the first quantities.

CREATE TEMP TABLE reentered ON COMMIT DROP AS
SELECT o.id AS live_id, row_number() OVER (ORDER BY o.reference) AS rank,
    (SELECT max(id) FROM order_salesorder) + row_number() OVER (ORDER BY o.reference) AS new_id
FROM order_salesorder o JOIN bucket b ON b.order_id = o.id
WHERE b.n < 14 AND o.status = 30 AND o.customer_reference <> ''
    AND EXISTS (SELECT FROM order_salesorderlineitem l WHERE l.order_id = o.id);

INSERT INTO order_salesorder (id, reference, reference_int, description, link, creation_date, issue_date, start_date,
    target_date, status, customer_reference, created_by_id, customer_id, responsible_id, contact_id,
    address_id, project_code_id, order_currency, total_price, total_price_currency, metadata, barcode_data,
    barcode_hash, updated_at)
SELECT r.new_id, 'SO' || 9000 + r.rank, 9000 + r.rank, 'Cancelled and entered again as ' || o.reference, '',
    o.creation_date - 3, o.creation_date - 2, NULL, o.target_date, 40, o.customer_reference, o.created_by_id,
    o.customer_id, o.responsible_id, o.contact_id, o.address_id, o.project_code_id, o.order_currency, NULL,
    o.total_price_currency, '{}', '', '', loaded
FROM reentered r JOIN order_salesorder o ON o.id = r.live_id, instant;

INSERT INTO order_salesorderlineitem (id, quantity, reference, notes, order_id, part_id, sale_price,
    sale_price_currency, shipped, target_date, metadata, link, project_code_id, line, line_int, discount)
SELECT (SELECT max(id) FROM order_salesorderlineitem) + row_number() OVER (ORDER BY r.rank, l.id),
    -- The first line is the one that was changed.
    l.quantity + CASE WHEN l.id = min(l.id) OVER (PARTITION BY l.order_id)
        THEN greatest(1, ceil(l.quantity * 0.2)) ELSE 0 END,
    l.reference, '', r.new_id, l.part_id, l.sale_price, l.sale_price_currency, 0, l.target_date, '{}', '',
    l.project_code_id, l.line, l.line_int, l.discount
FROM reentered r JOIN order_salesorderlineitem l ON l.order_id = r.live_id;
INSERT INTO order_salesorderextraline (id, quantity, reference, notes, target_date, context, price_currency,
    price, order_id, metadata, link, description, project_code_id, line, line_int, discount)
SELECT (SELECT max(id) FROM order_salesorderextraline) + row_number() OVER (ORDER BY r.rank, l.id),
    l.quantity, l.reference, '', l.target_date, NULL, l.price_currency, l.price, r.new_id, '{}', '',
    l.description, l.project_code_id, l.line, l.line_int, l.discount
FROM reentered r JOIN order_salesorderextraline l ON l.order_id = r.live_id;

UPDATE order_salesorder o SET customer_reference = '' FROM reentered r WHERE r.live_id = o.id;
UPDATE audit_auditlogentry a SET changes = CASE WHEN a.action = 0
    THEN a.changes || '{"customer_reference": [null, ""]}' ELSE a.changes - 'customer_reference' END
FROM order_log l JOIN reentered r ON r.live_id = l.order_id
WHERE l.id = a.id AND a.changes ? 'customer_reference';
-- An entry for an edit that changed nothing else would now be empty.
DELETE FROM audit_auditlogentry a USING order_log l JOIN reentered r ON r.live_id = l.order_id
WHERE l.id = a.id AND a.changes = '{}';

---------------------------------------------------------------------------------------------------
-- change: part-consignments
-- An order that went out as one shipment becomes two. The first line's stock leaves earlier, under its own
-- tracking and invoice numbers, so the order's own dispatch date stays that of its last shipment.

CREATE TEMP TABLE consigned ON COMMIT DROP AS
SELECT s.id AS shipment_id, s.order_id, first_line,
    o.issue_date + (s.shipment_date - o.issue_date) / 2 AS sent,
    (SELECT max(id) FROM order_salesordershipment) + row_number() OVER (ORDER BY o.reference) AS new_id
FROM order_salesordershipment s
JOIN order_salesorder o ON o.id = s.order_id
JOIN bucket b ON b.order_id = o.id
JOIN (SELECT shipment_id, min(line_id) AS first_line FROM order_salesorderallocation
      GROUP BY shipment_id HAVING count(DISTINCT line_id) > 1) a ON a.shipment_id = s.id
WHERE b.n BETWEEN 14 AND 39 AND o.status IN (20, 30) AND s.shipment_date - o.issue_date >= 4
    AND length(s.tracking_number) >= 8 AND s.invoice_number ~ '[0-9]{5}$'
    AND NOT EXISTS (SELECT FROM order_salesordershipment other
                    WHERE other.order_id = s.order_id AND other.id <> s.id);

INSERT INTO order_salesordershipment (id, shipment_date, reference, checked_by_id, order_id,
    tracking_number, invoice_number, link, metadata, delivery_date, barcode_data, barcode_hash,
    shipment_address_id, contact_id)
SELECT c.new_id, c.sent, 'PART-1', s.checked_by_id, s.order_id,
    translate(s.tracking_number, '0123456789', '3852690417'),
    left(s.invoice_number, -5) || pg_temp.digits('invoice:' || s.invoice_number, 5), '', '{}',
    c.sent + (s.delivery_date - s.shipment_date), '', '', s.shipment_address_id, s.contact_id
FROM consigned c JOIN order_salesordershipment s ON s.id = c.shipment_id;
UPDATE order_salesorderallocation a SET shipment_id = c.new_id
FROM consigned c WHERE a.shipment_id = c.shipment_id AND a.line_id = c.first_line;

---------------------------------------------------------------------------------------------------
-- change: delivery-dates
-- The delivery date is lost. For some orders a note still has it. For the rest nothing does.

CREATE TEMP TABLE undelivered ON COMMIT DROP AS
SELECT s.id AS shipment_id, s.order_id, s.delivery_date, b.n BETWEEN 40 AND 49 AS noted
FROM order_salesordershipment s JOIN bucket b USING (order_id)
WHERE b.n BETWEEN 40 AND 61 AND s.delivery_date IS NOT NULL;

INSERT INTO common_note (id, metadata, updated, model_id, title, description, content, model_type_id,
    template, updated_by_id, "primary")
SELECT (SELECT max(id) FROM common_note) + row_number() OVER (ORDER BY order_id), '{}', loaded, order_id,
    'Carrier confirmation', '', content,
    (SELECT id FROM django_content_type WHERE app_label = 'order' AND model = 'salesorder'),
    false, NULL,
    NOT EXISTS (SELECT FROM common_note n JOIN django_content_type t ON t.id = n.model_type_id
                WHERE t.model = 'salesorder' AND n.model_id = order_id AND n."primary")
FROM (SELECT u.order_id, string_agg('Shipment ' || s.reference || ', tracking ' || s.tracking_number
             || ': signed for on ' || to_char(u.delivery_date, 'FMDD FMMonth YYYY') || '.', E'\n'
             ORDER BY s.id) AS content
      FROM undelivered u JOIN order_salesordershipment s ON s.id = u.shipment_id
      WHERE noted GROUP BY u.order_id) notes, instant;
UPDATE order_salesordershipment s SET delivery_date = NULL FROM undelivered u WHERE u.shipment_id = s.id;

---------------------------------------------------------------------------------------------------
-- change: purchase-packs
-- The same purchases, counted in packs. Units, order totals and price per unit are all unchanged.

CREATE TEMP TABLE packed ON COMMIT DROP AS
SELECT sp.id, CASE WHEN bool_and(l.quantity % 50 = 0 AND l.received % 50 = 0) THEN 50 ELSE 10 END AS size
FROM part_supplierpart sp
JOIN part_part p ON p.id = sp.part_id
JOIN order_purchaseorderlineitem l ON l.part_id = sp.id
WHERE sp.pack_quantity = '' AND sp.pack_quantity_native = 1 AND coalesce(p.units, '') = ''
    AND pg_temp.pick('pack:' || sp."SKU") < 30
GROUP BY sp.id HAVING bool_and(l.quantity % 10 = 0 AND l.received % 10 = 0);

UPDATE part_supplierpart sp SET pack_quantity = size::text, pack_quantity_native = size
FROM packed p WHERE p.id = sp.id;
UPDATE order_purchaseorderlineitem l SET
    quantity = l.quantity / size, received = l.received / size, purchase_price = l.purchase_price * size
FROM packed p WHERE p.id = l.part_id;
-- InvenTree looks a price up by the line's own quantity, so a price break's quantity is in packs too.
-- In two steps, through negative numbers, because a part's quantities must differ after each row: in one
-- step 1,000 pieces could become 100 packs of 10 while the break at 100 pieces still has that number.
UPDATE part_supplierpricebreak b SET price = b.price * size, quantity = -b.quantity / size
FROM packed p WHERE p.id = b.part_id;
UPDATE part_supplierpricebreak b SET quantity = -b.quantity FROM packed p WHERE p.id = b.part_id;

---------------------------------------------------------------------------------------------------
-- change: closed-short
-- Completed orders whose lines asked for more than was supplied. What was supplied does not change.

-- A line with an entry in the audit log is left out, because the entry states its quantity.
CREATE TEMP VIEW logged_line AS
SELECT t.model, a.object_pk FROM audit_auditlogentry a JOIN django_content_type t ON t.id = a.content_type_id
WHERE t.app_label = 'order' AND t.model IN ('salesorderlineitem', 'purchaseorderlineitem');

CREATE TEMP TABLE short_sale ON COMMIT DROP AS
SELECT l.id, l.order_id FROM order_salesorderlineitem l
JOIN order_salesorder o ON o.id = l.order_id JOIN bucket b ON b.order_id = o.id
WHERE b.n BETWEEN 62 AND 76 AND o.status = 30 AND l.shipped = l.quantity
    AND (('salesorderlineitem', l.id::text) NOT IN (SELECT model, object_pk FROM logged_line))
    AND (l.id = (SELECT min(id) FROM order_salesorderlineitem f WHERE f.order_id = o.id)
         OR pg_temp.pick('sale-line:' || o.reference || ':' || l.line_int) < 30);
UPDATE order_salesorderlineitem l SET quantity = l.quantity + greatest(1, ceil(l.quantity * 0.25))
FROM short_sale s WHERE s.id = l.id;

-- Four of the demo's purchase orders already have no total, or one that differs from their lines. They are left alone.
CREATE TEMP VIEW purchase_total AS
SELECT o.id, coalesce((SELECT sum(quantity * purchase_price * (1 - discount / 100))
                       FROM order_purchaseorderlineitem l WHERE l.order_id = o.id), 0)
           + coalesce((SELECT sum(quantity * price * (1 - discount / 100))
                       FROM order_purchaseorderextraline l WHERE l.order_id = o.id), 0) AS total
FROM order_purchaseorder o;
CREATE TEMP TABLE short_purchase ON COMMIT DROP AS
SELECT l.id, l.order_id FROM order_purchaseorderlineitem l
JOIN order_purchaseorder o ON o.id = l.order_id JOIN purchase_total t ON t.id = o.id
WHERE pg_temp.pick('purchase:' || o.reference) < 25 AND o.status = 30 AND l.received = l.quantity
    AND l.purchase_price IS NOT NULL AND abs(o.total_price - t.total) < 0.000001
    AND (('purchaseorderlineitem', l.id::text) NOT IN (SELECT model, object_pk FROM logged_line))
    AND (l.id = (SELECT min(id) FROM order_purchaseorderlineitem f WHERE f.order_id = o.id)
         OR pg_temp.pick('purchase-line:' || o.reference || ':' || l.id) < 30);
UPDATE order_purchaseorderlineitem l SET quantity = l.quantity + greatest(1, ceil(l.quantity * 0.25))
FROM short_purchase s WHERE s.id = l.id;

-- Each of these orders has one currency, which the checks below confirm.
UPDATE order_salesorder o SET total_price =
    (SELECT sum(quantity * sale_price * (1 - discount / 100))
     FROM order_salesorderlineitem l WHERE l.order_id = o.id)
    + coalesce((SELECT sum(quantity * price * (1 - discount / 100))
                FROM order_salesorderextraline l WHERE l.order_id = o.id), 0)
WHERE o.id IN (SELECT order_id FROM short_sale UNION SELECT new_id FROM reentered);
UPDATE order_purchaseorder o SET total_price = t.total
FROM purchase_total t WHERE t.id = o.id AND o.id IN (SELECT order_id FROM short_purchase);

---------------------------------------------------------------------------------------------------
-- change: shared-skus
-- A wholesaler offers parts under the SKU of the distributor that it buys from, in packs and in other currencies.
-- Every new price lies inside the part's existing price range, so its stored pricing stays right.

CREATE TEMP TABLE offer ON COMMIT DROP AS
SELECT DISTINCT ON (sp.part_id) sp.*, r.low, r.high,
    (ARRAY[25, 100])[1 + pg_temp.pick('offer-size:' || sp."SKU") % 2] AS size,
    (ARRAY['CNY', 'CAD', 'AUD'])[1 + pg_temp.pick('offer-currency:' || sp."SKU") % 3] AS currency
FROM part_supplierpart sp
JOIN part_part p ON p.id = sp.part_id AND p.active AND p.purchaseable AND coalesce(p.units, '') = ''
JOIN (SELECT s.part_id,
          greatest(min(b.price / x.value / s.pack_quantity_native), min(pp.supplier_price_min)) AS low,
          least(max(b.price / x.value / s.pack_quantity_native), min(pp.supplier_price_max)) AS high
      FROM part_supplierpricebreak b JOIN part_supplierpart s ON s.id = b.part_id
      JOIN exchange_rate x ON x.currency = b.price_currency
      JOIN part_partpricing pp ON pp.part_id = s.part_id AND pp.supplier_price_min_currency = 'USD'
      GROUP BY s.part_id) r ON r.part_id = sp.part_id AND r.high > r.low * 1.3
WHERE pg_temp.pick('offer:' || p.name) < 60 AND sp.id NOT IN (SELECT id FROM packed)
ORDER BY sp.part_id, md5('rest-gauntlet-part-2:offer:' || sp."SKU");

CREATE TEMP TABLE wholesaler ON COMMIT DROP AS SELECT max(id) + 1 AS id FROM company_company;
INSERT INTO company_company (id, name, description, website, phone, email, contact, link, image, is_customer,
    is_supplier, is_manufacturer, currency, metadata, active, tax_id, is_internal)
SELECT id, 'Tradelane Components', 'Wholesaler of electronic components', '', '', '', '', '', '', false, true,
    false, 'AUD', '{}', true, '', false
FROM wholesaler;

CREATE TEMP TABLE offer_copy ON COMMIT DROP AS
SELECT *, (SELECT max(id) FROM part_supplierpart) + row_number() OVER (ORDER BY part_id) AS new_id FROM offer;
INSERT INTO part_supplierpart (id, "SKU", link, description, note, base_cost, packaging, multiple, part_id,
    supplier_id, manufacturer_part_id, availability_updated, available, barcode_data, barcode_hash, updated,
    metadata, pack_quantity, pack_quantity_native, active, "primary", lead_time_days)
SELECT o.new_id, o."SKU", '', o.description, NULL, 0, NULL, 1, o.part_id, w.id, o.manufacturer_part_id, NULL, 0,
    '', '', loaded, '{}', o.size::text, o.size, true, false, NULL
FROM offer_copy o, wholesaler w, instant;
INSERT INTO part_supplierpricebreak (id, quantity, part_id, price, price_currency, updated)
SELECT (SELECT max(id) FROM part_supplierpricebreak) + row_number() OVER (ORDER BY o.new_id, q.quantity),
    q.quantity, o.new_id, round((o.low + (o.high - o.low) * q.share) * x.value * o.size, 4), o.currency,
    loaded
FROM offer_copy o
CROSS JOIN LATERAL (VALUES (1, 0.30 + pg_temp.pick('offer-one:' || o."SKU") / 250.0),
                           (10, 0.05 + pg_temp.pick('offer-ten:' || o."SKU") / 500.0)) AS q(quantity, share)
JOIN exchange_rate x ON x.currency = o.currency, instant;

---------------------------------------------------------------------------------------------------
-- change: depot-rooms, quarantine
-- Only stock that is free to use: on hand, and not allocated, sold, installed, used up or being built.

CREATE TEMP TABLE free_stock ON COMMIT DROP AS
SELECT s.id, s.location_id, pg_temp.pick('stock:' || p.name || ':' || coalesce(s.batch, '') || ':' || s.id) AS n
FROM stock_stockitem s JOIN part_part p ON p.id = s.part_id
WHERE s.status = 10 AND s.status_custom_key IS NULL AND s.quantity > 0 AND s.location_id IS NOT NULL
    AND num_nulls(s.belongs_to_id, s.sales_order_id, s.customer_id, s.consumed_by_id) = 4 AND NOT s.is_building
    AND NOT EXISTS (SELECT FROM order_salesorderallocation a WHERE a.item_id = s.id)
    AND NOT EXISTS (SELECT FROM order_transferorderallocation a WHERE a.item_id = s.id)
    AND NOT EXISTS (SELECT FROM build_builditem a WHERE a.stock_item_id = s.id);

CREATE TEMP TABLE room ON COMMIT DROP AS
SELECT l.id AS old_id, l.name, l.description, rank,
    (SELECT max(id) FROM stock_stocklocation) + 1 + rank AS new_id
FROM (SELECT *, row_number() OVER (ORDER BY name) AS rank FROM stock_stocklocation
      WHERE pathstring LIKE 'Factory/Storage Room %') l;
INSERT INTO stock_stocklocation (id, name, description, parent_id, level, lft, rght, tree_id, owner_id, metadata,
    pathstring, icon, barcode_data, barcode_hash, structural, external, location_type_id, exclude_from_stock)
SELECT max(l.id) + 1, 'Millbrook Depot', 'Second site', NULL::int, 0, 1, 2 + 2 * (SELECT count(*) FROM room),
    max(l.tree_id) + 1, NULL::int, '{}'::jsonb, 'Millbrook Depot', '', '', '', false, false, NULL::int, false
FROM stock_stocklocation l;
INSERT INTO stock_stocklocation (id, name, description, parent_id, level, lft, rght, tree_id, owner_id, metadata,
    pathstring, icon, barcode_data, barcode_hash, structural, external, location_type_id, exclude_from_stock)
SELECT r.new_id, r.name, r.description, d.id, 1, 2 * r.rank, 2 * r.rank + 1, d.tree_id, NULL, '{}',
    d.name || '/' || r.name, '', '', '', false, false, NULL, false
FROM room r, stock_stocklocation d WHERE d.pathstring = 'Millbrook Depot';

UPDATE stock_stockitem s SET location_id = r.new_id
FROM free_stock f JOIN room r ON r.old_id = f.location_id WHERE f.id = s.id AND f.n >= 65;
UPDATE stock_stockitem s SET status = 75 FROM free_stock f WHERE f.id = s.id AND f.n < 15;

---------------------------------------------------------------------------------------------------
-- Checks. Any failure undoes the whole recipe.

SET CONSTRAINTS ALL IMMEDIATE;

DO $check$
DECLARE
    rule text;
    broken bigint;
BEGIN
    FOR rule, broken IN
        SELECT 'contact and address belong to the customer', count(*) FROM order_salesorder o
            LEFT JOIN company_contact c ON c.id = o.contact_id LEFT JOIN company_address a ON a.id = o.address_id
            WHERE c.company_id <> o.customer_id OR a.company_id <> o.customer_id
        UNION ALL SELECT 'shipment contact and address belong to the customer', count(*)
            FROM order_salesordershipment s JOIN order_salesorder o ON o.id = s.order_id
            LEFT JOIN company_contact c ON c.id = s.contact_id
            LEFT JOIN company_address a ON a.id = s.shipment_address_id
            WHERE c.company_id <> o.customer_id OR a.company_id <> o.customer_id
        UNION ALL SELECT 'shipped stock is with the order''s customer', count(*) FROM stock_stockitem s
            JOIN moved m ON m.order_id = s.sales_order_id WHERE s.customer_id = m.old_id
        UNION ALL SELECT 'the older account has every order from before 2026, and no other', count(*)
            FROM order_salesorder o JOIN account a ON a.split
                AND (o.customer_id = a.old_id AND o.creation_date < '2026-01-01'
                     OR o.customer_id = a.new_id AND o.creation_date >= '2026-01-01')
        UNION ALL SELECT 'the log names an order''s customer as the order does', count(*)
            FROM audit_auditlogentry a JOIN moved m ON true
            JOIN order_salesorder o ON o.id = m.order_id JOIN company_company c ON c.id = m.old_id
            WHERE position(o.reference || ' - ' || c.name IN a.object_repr) > 0
              AND position(m.new_name IN a.object_repr) = 0
        UNION ALL SELECT 'one primary address for each company', count(*) FROM (
            SELECT FROM company_address JOIN account ON new_id = company_id
            GROUP BY company_id HAVING count(*) FILTER (WHERE "primary") <> 1) x
        UNION ALL SELECT 'shipped quantity matches the allocations that were sent', count(*) FROM (
            SELECT l.shipped, coalesce(sum(a.quantity) FILTER (WHERE s.shipment_date IS NOT NULL), 0) AS sent
            FROM order_salesorderlineitem l JOIN part_part p ON p.id = l.part_id AND NOT p.virtual
            LEFT JOIN order_salesorderallocation a ON a.line_id = l.id
            LEFT JOIN order_salesordershipment s ON s.id = a.shipment_id GROUP BY l.id) x WHERE shipped <> sent
        UNION ALL SELECT 'every shipment of a divided order has stock', count(*) FROM consigned c
            WHERE NOT EXISTS (SELECT FROM order_salesorderallocation a WHERE a.shipment_id = c.shipment_id)
               OR NOT EXISTS (SELECT FROM order_salesorderallocation a WHERE a.shipment_id = c.new_id)
        UNION ALL SELECT 'an order''s dates are in sequence', count(*) FROM order_salesordershipment s
            JOIN consigned c ON c.new_id = s.id JOIN order_salesorder o ON o.id = s.order_id
            WHERE s.shipment_date < o.issue_date OR s.shipment_date >= o.shipment_date
               OR s.delivery_date < s.shipment_date
        UNION ALL SELECT 'tracking and invoice numbers of new shipments are new', count(*)
            FROM consigned c JOIN order_salesordershipment n ON n.id = c.new_id
            JOIN order_salesordershipment s ON s.id <> n.id
                AND (s.tracking_number = n.tracking_number OR s.invoice_number = n.invoice_number)
        UNION ALL SELECT 'sales order totals match their lines, in one currency', count(*)
            FROM order_salesorder o WHERE (abs(o.total_price
                - coalesce((SELECT sum(quantity * sale_price * (1 - discount / 100))
                            FROM order_salesorderlineitem l WHERE l.order_id = o.id), 0)
                - coalesce((SELECT sum(quantity * price * (1 - discount / 100))
                            FROM order_salesorderextraline l WHERE l.order_id = o.id), 0)) < 0.01) IS NOT TRUE
        UNION ALL SELECT 'a changed order has one currency', count(*) FROM order_salesorder o
            WHERE o.id IN (SELECT order_id FROM short_sale UNION SELECT new_id FROM reentered)
              AND (EXISTS (SELECT FROM order_salesorderlineitem l WHERE l.order_id = o.id
                           AND (l.sale_price IS NULL OR l.sale_price_currency <> o.total_price_currency))
                   OR EXISTS (SELECT FROM order_salesorderextraline l WHERE l.order_id = o.id
                              AND l.price IS NOT NULL AND l.price_currency <> o.total_price_currency))
        UNION ALL SELECT 'a changed purchase order has one currency', count(*) FROM order_purchaseorder o
            WHERE o.id IN (SELECT order_id FROM short_purchase)
              AND (EXISTS (SELECT FROM order_purchaseorderlineitem l WHERE l.order_id = o.id
                           AND l.purchase_price IS NOT NULL
                           AND l.purchase_price_currency <> o.total_price_currency)
                   OR EXISTS (SELECT FROM order_purchaseorderextraline l WHERE l.order_id = o.id
                              AND l.price IS NOT NULL AND l.price_currency <> o.total_price_currency))
        UNION ALL SELECT 'four purchase orders have no total that matches their lines, as before', count(*) - 4
            FROM order_purchaseorder o JOIN purchase_total t ON t.id = o.id
            WHERE (abs(o.total_price - t.total) < 0.01) IS NOT TRUE
        UNION ALL SELECT 'packs are whole', count(*) FROM order_purchaseorderlineitem l
            JOIN packed p ON p.id = l.part_id WHERE l.quantity % 1 <> 0 OR l.received % 1 <> 0
        UNION ALL SELECT 'price breaks start at whole packs', count(*) FROM part_supplierpricebreak b
            JOIN packed p ON p.id = b.part_id WHERE b.quantity % 1 <> 0 OR b.quantity < 1
        UNION ALL SELECT 'a new price is inside the part''s stored price range', count(*)
            FROM offer_copy o JOIN part_supplierpricebreak b ON b.part_id = o.new_id
            JOIN exchange_rate x ON x.currency = b.price_currency
            JOIN part_partpricing pp ON pp.part_id = o.part_id
            WHERE b.price / o.size / x.value NOT BETWEEN pp.supplier_price_min AND pp.supplier_price_max
        UNION ALL SELECT 'no update to a customer''s record', count(*) FROM registered r
            JOIN company_company c USING (id) WHERE (c.name, c.tax_id, c.active) <> (r.name, r.tax_id, r.active)
    LOOP
        IF broken <> 0 THEN
            RAISE EXCEPTION 'recipe check failed, % rows: %', broken, rule;
        END IF;
    END LOOP;
END
$check$;
