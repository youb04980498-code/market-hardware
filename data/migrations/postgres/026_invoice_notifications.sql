-- Step 21 (ADR 0027): order confirmation e-mails with the invoice attached, sent to Mailpit.
-- The notification worker (Payments-owned, market_payments_api role) consumes invoice.ready and records one
-- delivery per invoice in payments.notification_deliveries (table and rules from 001/004: UNIQUE(invoice_id,
-- recipient), SENT only for an ISSUED invoice, SENT requires sent_at and attempts > 0). Additive only.

-- 1. Sending state: retry schedule (also the lease of the worker sending it) and the stable Message-ID.
ALTER TABLE payments.notification_deliveries
 ADD COLUMN next_attempt_at timestamptz,
 ADD COLUMN message_id text,
 ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX notification_deliveries_due_idx ON payments.notification_deliveries(next_attempt_at)
 WHERE status='PENDING';

-- 2. A logical notification is sent once per invoice, whatever the address: a replayed invoice.ready after the
--    customer changed e-mail must not produce a second message. (UNIQUE(invoice_id,recipient) stays.)
CREATE UNIQUE INDEX notification_deliveries_one_per_invoice ON payments.notification_deliveries(invoice_id);

-- 3. A delivery that has been sent is final: no going back to PENDING or FAILED, no other recipient.
CREATE FUNCTION payments.guard_notification() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.status='SENT' AND (NEW.status<>'SENT' OR NEW.recipient<>OLD.recipient OR NEW.sent_at IS DISTINCT FROM OLD.sent_at) THEN
  RAISE EXCEPTION 'A sent notification is final' USING ERRCODE='23514';
 END IF;
 IF NEW.attempts < OLD.attempts THEN
  RAISE EXCEPTION 'Notification attempts never decrease' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION payments.guard_notification() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION payments.guard_notification() TO market_payments;
CREATE TRIGGER notification_final BEFORE UPDATE ON payments.notification_deliveries FOR EACH ROW
 EXECUTE FUNCTION payments.guard_notification();
