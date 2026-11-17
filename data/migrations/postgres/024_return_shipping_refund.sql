-- Step 5b (ADR 0019): the shipping fee is refunded with the return that completes the return of the whole order
-- (French withdrawal right: the standard delivery cost is refunded when every item comes back), never with a
-- partial return and never twice. The amount comes from Orders through its API; the database checks when it may
-- be refunded: every unit of every parcel of the order is delivered and covered by a non-rejected return.

ALTER TABLE inventory.returns ADD COLUMN shipping_refund_cents bigint NOT NULL DEFAULT 0 CHECK (shipping_refund_cents >= 0);

CREATE OR REPLACE FUNCTION inventory.guard_return() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE allowed boolean; undecided bigint; lines bigint; value bigint; shipped bigint; returned bigint; open_parcels bigint;
BEGIN
 IF (NEW.return_id, NEW.shipment_id, NEW.order_id, NEW.requested_at, NEW.reason)
    IS DISTINCT FROM (OLD.return_id, OLD.shipment_id, OLD.order_id, OLD.requested_at, OLD.reason) THEN
  RAISE EXCEPTION 'Return identity is immutable' USING ERRCODE='23514';
 END IF;
 IF OLD.status IN ('REFUNDED','REJECTED') THEN
  RAISE EXCEPTION 'A % return is final', lower(OLD.status) USING ERRCODE='23514';
 END IF;
 IF NEW.shipping_refund_cents <> OLD.shipping_refund_cents AND NEW.status IS DISTINCT FROM 'REFUNDED' THEN
  RAISE EXCEPTION 'The shipping fee is refunded only with the refund of the return' USING ERRCODE='23514';
 END IF;
 IF NEW.status IS DISTINCT FROM OLD.status THEN
  allowed := CASE OLD.status
   WHEN 'REQUESTED' THEN NEW.status IN ('APPROVED','REJECTED')
   WHEN 'APPROVED' THEN NEW.status = 'RECEIVED'
   WHEN 'RECEIVED' THEN NEW.status = 'REFUNDED'
   ELSE false END;
  IF NOT allowed THEN
   RAISE EXCEPTION 'Invalid return transition % -> %', OLD.status, NEW.status USING ERRCODE='23514';
  END IF;
  IF NEW.status IN ('APPROVED','REJECTED') THEN
   NEW.decided_at := now();
   SELECT count(*) INTO lines FROM inventory.return_items WHERE return_id = NEW.return_id;
   IF lines = 0 AND NEW.status = 'APPROVED' THEN
    RAISE EXCEPTION 'An empty return cannot be approved' USING ERRCODE='23514';
   END IF;
  ELSIF NEW.status = 'RECEIVED' THEN
   SELECT count(*) FILTER (WHERE disposition IS NULL) INTO undecided FROM inventory.return_items WHERE return_id = NEW.return_id;
   IF undecided > 0 THEN
    RAISE EXCEPTION 'Every returned line needs a disposition (RESTOCK or SCRAP) on reception' USING ERRCODE='23514';
   END IF;
   NEW.received_at := now();
  ELSIF NEW.status = 'REFUNDED' THEN
   SELECT coalesce(sum(quantity::bigint * unit_price_cents), 0) INTO value FROM inventory.return_items WHERE return_id = NEW.return_id;
   IF NEW.refund_cents IS NULL OR NEW.refund_cents > value + NEW.shipping_refund_cents THEN
    RAISE EXCEPTION 'The refund cannot exceed the value of the returned lines' USING ERRCODE='23514',
     DETAIL = format('%s requested, %s returned, %s shipping', NEW.refund_cents, value, NEW.shipping_refund_cents);
   END IF;
   IF NEW.shipping_refund_cents > 0 THEN
    IF EXISTS (SELECT 1 FROM inventory.returns WHERE order_id = NEW.order_id AND return_id <> NEW.return_id
               AND shipping_refund_cents > 0) THEN
     RAISE EXCEPTION 'The shipping fee of an order is refunded only once' USING ERRCODE='23514';
    END IF;
    SELECT count(*) FILTER (WHERE status <> 'DELIVERED') INTO open_parcels FROM inventory.shipments WHERE order_id = NEW.order_id;
    SELECT coalesce(sum(i.quantity), 0) INTO shipped
     FROM inventory.shipment_items i JOIN inventory.shipments s USING (shipment_id) WHERE s.order_id = NEW.order_id;
    SELECT coalesce(sum(ri.quantity), 0) INTO returned
     FROM inventory.return_items ri JOIN inventory.returns r USING (return_id)
     WHERE r.order_id = NEW.order_id AND r.status <> 'REJECTED';
    IF open_parcels > 0 OR returned < shipped THEN
     RAISE EXCEPTION 'The shipping fee is refunded only when the whole order is returned' USING ERRCODE='23514',
      DETAIL = format('%s of %s delivered units returned', returned, shipped);
    END IF;
   END IF;
   NEW.refunded_at := now();
  END IF;
 END IF;
 RETURN NEW;
END $$;
