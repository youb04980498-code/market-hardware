-- Step 7 (ADR 0016): logistics indicators over a period read parcels by their own dates. Measured on the volume
-- database (279 378 parcels, docs/evidence/etape7-logistique): without these indexes every indicator read
-- scanned the whole table three times, even for a single day. Partial and covering: each index only holds the
-- parcels its measure counts, with the columns it needs, so the reads are index-only scans.
CREATE INDEX shipments_shipped_at_idx ON inventory.shipments(shipped_at) INCLUDE (warehouse_id, created_at)
 WHERE shipped_at IS NOT NULL;
CREATE INDEX shipments_delivered_at_idx ON inventory.shipments(delivered_at)
 INCLUDE (warehouse_id, promised_at, delivery_attempts) WHERE status = 'DELIVERED';
CREATE INDEX shipments_returned_at_idx ON inventory.shipments(updated_at) INCLUDE (warehouse_id)
 WHERE status = 'RETURNED';
