-- Step 5 follow-up, measured on the volume database (docs/evidence/etape5-logistique): the staff logistics view
-- counted parcels by status over the whole table (279 378 parcels, 99 % already delivered or returned), 171 ms
-- per page load. Operations only follow open parcels: a partial index keeps them apart, so counting and listing
-- them reads a few hundred index entries whatever the size of the history.
DROP INDEX inventory.shipments_status_idx;
CREATE INDEX shipments_open_idx ON inventory.shipments(status, shipment_id)
 WHERE status NOT IN ('DELIVERED','RETURNED','CANCELLED');
