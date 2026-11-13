-- Step 2: same business rules, evaluated only for the rows a statement actually changes.
-- Migrations 002/005/008 stay untouched; their functions and triggers are replaced here.

-- 1. Invoice <-> payment consistency.
-- Before: every invoice insert/update and every payment update re-scanned the whole
-- invoices x payments join at commit (quadratic in the number of invoices).
-- After: the deferred check re-reads only the touched invoice (by invoice_id) or the invoices of the
-- touched payment (by the unique payment_id), at commit time, so later changes in the same
-- transaction are still seen. Untouched rows cannot become invalid: these are the only writers.
CREATE OR REPLACE FUNCTION payments.check_invoice() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE invalid boolean;
BEGIN
 IF TG_TABLE_NAME='invoices' THEN
  SELECT EXISTS(SELECT 1 FROM payments.invoices i JOIN payments.payments p USING(payment_id)
   WHERE i.invoice_id=NEW.invoice_id
     AND (p.status NOT IN ('SUCCEEDED','REFUNDED') OR i.order_id<>p.order_id OR i.total_cents<>p.amount_cents)) INTO invalid;
 ELSE
  SELECT EXISTS(SELECT 1 FROM payments.invoices i JOIN payments.payments p USING(payment_id)
   WHERE i.payment_id=NEW.payment_id
     AND (p.status NOT IN ('SUCCEEDED','REFUNDED') OR i.order_id<>p.order_id OR i.total_cents<>p.amount_cents)) INTO invalid;
 END IF;
 IF invalid THEN RAISE EXCEPTION 'Invoice must match an eligible payment' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
-- A payment update can only break an invoice through the fields the invoice depends on.
DROP TRIGGER payment_invoice ON payments.payments;
CREATE CONSTRAINT TRIGGER payment_invoice AFTER UPDATE ON payments.payments
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
 WHEN ((OLD.payment_id,OLD.order_id,OLD.amount_cents,OLD.status) IS DISTINCT FROM (NEW.payment_id,NEW.order_id,NEW.amount_cents,NEW.status))
 EXECUTE FUNCTION payments.check_invoice();

-- 2. Warehouse capacity.
-- Before: every stock update, including a reservation that only changes reserved_quantity,
-- locked the warehouse row and summed its whole stock: all checkouts of a warehouse were serialized.
-- After: only changes that can increase the warehouse load (insert, quantity increase, warehouse move)
-- take the lock and run the check. Reserving, releasing or shipping never raises the load.
DROP TRIGGER stock_capacity ON inventory.stock;
CREATE TRIGGER stock_capacity BEFORE INSERT ON inventory.stock
 FOR EACH ROW EXECUTE FUNCTION inventory.guard_capacity();
CREATE TRIGGER stock_capacity_growth BEFORE UPDATE OF quantity,warehouse_id ON inventory.stock
 FOR EACH ROW WHEN (NEW.quantity > OLD.quantity OR NEW.warehouse_id IS DISTINCT FROM OLD.warehouse_id)
 EXECUTE FUNCTION inventory.guard_capacity();
-- guard_capacity also stamped updated_at on every stock update; keep that behaviour, without the lock.
CREATE FUNCTION inventory.touch_stock() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 NEW.updated_at:=now();
 RETURN NEW;
END $$;
CREATE TRIGGER stock_touch BEFORE UPDATE ON inventory.stock FOR EACH ROW EXECUTE FUNCTION inventory.touch_stock();

-- 3. Reserved stock = active reservations: skip stock updates that leave the reservation balance unchanged.
DROP TRIGGER stock_reserved ON inventory.stock;
CREATE CONSTRAINT TRIGGER stock_reserved AFTER INSERT ON inventory.stock
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION inventory.check_reserved();
CREATE CONSTRAINT TRIGGER stock_reserved_change AFTER UPDATE ON inventory.stock
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
 WHEN ((OLD.product_id,OLD.warehouse_id,OLD.reserved_quantity) IS DISTINCT FROM (NEW.product_id,NEW.warehouse_id,NEW.reserved_quantity))
 EXECUTE FUNCTION inventory.check_reserved();
-- The check sums the ACTIVE reservations of one stock line: index-only scan on a small partial index.
CREATE INDEX reservations_active_stock_idx ON inventory.reservations(product_id,warehouse_id)
 INCLUDE (quantity) WHERE status='ACTIVE';

-- 4. Audit: serialise the row once instead of up to four times.
CREATE OR REPLACE FUNCTION monitoring.audit_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE current_row jsonb := to_jsonb(NEW);
BEGIN
 INSERT INTO monitoring.business_audit(table_name,operation,record_id,old_status,new_status,transaction_id)
 VALUES(TG_TABLE_SCHEMA||'.'||TG_TABLE_NAME,TG_OP,
 current_row->>CASE TG_TABLE_NAME WHEN 'orders' THEN 'order_id' WHEN 'payments' THEN 'payment_id'
  WHEN 'invoices' THEN 'invoice_id' ELSE 'reservation_id' END,
 CASE WHEN TG_OP='UPDATE' THEN to_jsonb(OLD)->>'status' ELSE NULL END,current_row->>'status',txid_current());
 RETURN NEW;
END $$;

-- 5. Outbox: same events; the row is serialised once, and updates that keep the status no longer
-- call the function at all (it returned immediately for them).
CREATE OR REPLACE FUNCTION monitoring.emit_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE event_kind text; aggregate text; aggregate_kind text; correlation uuid; cause uuid; idem text; current_row jsonb;
BEGIN
 IF monitoring.snapshot_seed() THEN RETURN NEW; END IF;
 IF TG_OP='UPDATE' AND NEW.status=OLD.status THEN RETURN NEW; END IF;
 current_row:=to_jsonb(NEW);
 aggregate_kind:=CASE TG_TABLE_NAME WHEN 'orders' THEN 'order' WHEN 'payments' THEN 'payment' ELSE 'reservation' END;
 aggregate:=current_row->>CASE TG_TABLE_NAME WHEN 'orders' THEN 'order_id' WHEN 'payments' THEN 'payment_id' ELSE 'reservation_id' END;
 event_kind:=CASE TG_TABLE_NAME
  WHEN 'orders' THEN CASE WHEN TG_OP='INSERT' THEN 'order.created' WHEN NEW.status='PAID' THEN 'order.confirmed'
   WHEN NEW.status='PAYMENT_FAILED' THEN 'order.failed' ELSE 'order.'||lower(NEW.status) END
  WHEN 'payments' THEN 'payment.'||lower(NEW.status)
  ELSE CASE NEW.status WHEN 'ACTIVE' THEN 'inventory.reserved' WHEN 'RELEASED' THEN 'inventory.reservation_released' ELSE 'inventory.committed' END END;
 correlation:=coalesce(nullif(current_setting('market.correlation_id',true),'')::uuid,gen_random_uuid());
 cause:=nullif(current_setting('market.causation_id',true),'')::uuid;
 idem:=nullif(current_setting('market.idempotency_key',true),'');
 EXECUTE format('INSERT INTO %I.outbox_events(event_id,event_type,event_version,aggregate_id,aggregate_type,payload,correlation_id,causation_id,idempotency_key,occurred_at) VALUES($1,$2,1,$3,$4,$5,$6,$7,$8,now())',TG_TABLE_SCHEMA)
 USING gen_random_uuid(),event_kind,aggregate,aggregate_kind,current_row-'simulation'-'checkout_key'-'owner_user_id'-'auth_user_id',correlation,cause,idem;
 RETURN NEW;
END $$;
DROP TRIGGER order_outbox ON orders.orders;
DROP TRIGGER payment_outbox ON payments.payments;
DROP TRIGGER inventory_outbox ON inventory.reservations;
CREATE TRIGGER order_outbox AFTER INSERT ON orders.orders FOR EACH ROW EXECUTE FUNCTION monitoring.emit_event();
CREATE TRIGGER order_outbox_status AFTER UPDATE OF status ON orders.orders FOR EACH ROW
 WHEN (OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION monitoring.emit_event();
CREATE TRIGGER payment_outbox AFTER INSERT ON payments.payments FOR EACH ROW EXECUTE FUNCTION monitoring.emit_event();
CREATE TRIGGER payment_outbox_status AFTER UPDATE OF status ON payments.payments FOR EACH ROW
 WHEN (OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION monitoring.emit_event();
CREATE TRIGGER inventory_outbox AFTER INSERT ON inventory.reservations FOR EACH ROW EXECUTE FUNCTION monitoring.emit_event();
CREATE TRIGGER inventory_outbox_status AFTER UPDATE OF status ON inventory.reservations FOR EACH ROW
 WHEN (OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION monitoring.emit_event();
