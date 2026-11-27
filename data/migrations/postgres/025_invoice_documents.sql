-- Step 20 (ADR 0026): automatic invoice PDFs.
-- The invoice worker (Payments-owned, market_payments_api role) consumes payment.succeeded, creates one
-- PENDING invoice per payment (UNIQUE payment_id since 001), renders the PDF into MinIO, then marks it ISSUED.
-- Additive only: existing invoices, triggers and the check_invoice / guard_invoice rules are unchanged.

-- 1. Invoice numbers for live invoices: FA-<year>-<6 digits>. The volume dataset uses MHV-<year>-<7 digits>,
--    so both series can never collide (invoice_number stays UNIQUE).
CREATE SEQUENCE payments.invoice_number_seq AS bigint MINVALUE 1;
GRANT USAGE,SELECT ON SEQUENCE payments.invoice_number_seq TO market_payments;

-- 2. Rendering state of a PENDING invoice: the worker retries with a growing delay when Orders or MinIO
--    is unavailable. These columns are not part of the financial identity guarded by guard_invoice.
ALTER TABLE payments.invoices
 ADD COLUMN render_attempts integer NOT NULL DEFAULT 0 CHECK (render_attempts >= 0),
 ADD COLUMN next_render_at timestamptz,
 ADD COLUMN last_error text;
CREATE INDEX invoices_pending_render_idx ON payments.invoices(next_render_at) WHERE status='PENDING';

-- 3. invoice.ready, written to the Payments outbox in the same transaction that issues the invoice.
--    The payload carries identifiers and amounts only: never the customer's e-mail or name.
CREATE FUNCTION payments.emit_invoice_ready() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF monitoring.snapshot_seed() THEN RETURN NEW; END IF;
 INSERT INTO payments.outbox_events(event_id,event_type,event_version,aggregate_id,aggregate_type,payload,
   correlation_id,causation_id,idempotency_key,occurred_at)
 VALUES(gen_random_uuid(),'invoice.ready',1,NEW.invoice_id::text,'invoice',
   jsonb_build_object('invoice_id',NEW.invoice_id,'invoice_number',NEW.invoice_number,'order_id',NEW.order_id,
     'payment_id',NEW.payment_id,'total_cents',NEW.total_cents,'pdf_object_key',NEW.pdf_object_key,
     'issued_at',NEW.issued_at,'status',NEW.status),
   coalesce(nullif(current_setting('market.correlation_id',true),'')::uuid,gen_random_uuid()),
   nullif(current_setting('market.causation_id',true),'')::uuid,
   'invoice:'||NEW.invoice_id,now());
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION payments.emit_invoice_ready() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION payments.emit_invoice_ready() TO market_payments;
CREATE TRIGGER invoice_ready AFTER UPDATE OF status ON payments.invoices FOR EACH ROW
 WHEN (OLD.status='PENDING' AND NEW.status='ISSUED') EXECUTE FUNCTION payments.emit_invoice_ready();

-- 4. The worker records each consumed event (deduplication by event_id) and its heartbeat.
GRANT SELECT,INSERT ON monitoring.consumer_inbox TO market_payments;
GRANT SELECT,INSERT,UPDATE ON monitoring.worker_status TO market_payments;
