"""Invoice worker (step 20, ADR 0026): payment.succeeded -> one invoice PDF in MinIO -> invoice.ready.

Payments-owned process (market_payments_api role, like checkout-saga for Orders). Each cycle:
  1. consumes market.payments.v1; a Kafka offset is committed only after the invoice row is committed, so a
     crash re-reads the event and the inbox + UNIQUE(payment_id) make that harmless (effectively once);
  2. renders the due PENDING invoices (retries with a growing delay when Orders or MinIO is unavailable);
  3. writes its heartbeat to monitoring.worker_status (compose healthcheck).

A new consumer group starts at the end of the topic (INVOICE_START_OFFSET=latest): payments made before the
worker's first start are not invoiced retroactively. `--catch-up-since` invoices them on purpose.
"""
import argparse
import json
import logging
import os
import time
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from market_common.common import env, transaction
from payment_service.clients.invoice_store import InvoiceStore, StoreUnavailable
from payment_service.services import invoicing

LOG = logging.getLogger('invoice-worker')
TOPIC = 'market.payments.v1'
GROUP = 'market-invoice-worker'


def consumer():
    from confluent_kafka import Consumer
    config = env()
    instance = Consumer({'bootstrap.servers': config.get('KAFKA_BOOTSTRAP_SERVERS', '127.0.0.1:9092'),
                         'group.id': GROUP, 'enable.auto.commit': False,
                         'auto.offset.reset': config.get('INVOICE_START_OFFSET', 'latest'),
                         'client.id': 'market-invoice-worker', 'log_level': 0})
    instance.subscribe([TOPIC])
    return instance


def handle(message):
    """True when the message is settled (processed, irrelevant or malformed); False to retry it."""
    try:
        document = json.loads(message.value())
        int(document['payload']['payment_id'])  # validates the shape before any write
    except (TypeError, ValueError, KeyError):
        LOG.error('Skipping malformed event at offset %s', message.offset())
        return True
    try:
        invoicing.record_payment(document)
        return True
    except Exception as exc:  # noqa: BLE001 -- database unavailable: keep the offset, retry later
        LOG.warning('Payment event not recorded yet: %s', type(exc).__name__)
        return False


def consume(kafka, budget=50):
    """Processes up to `budget` messages in order; stops at the first one that must be retried."""
    handled = 0
    while handled < budget:
        message = kafka.poll(0.5)
        if message is None:
            break
        if message.error():
            LOG.warning('Kafka: %s', message.error().name())
            break
        if not handle(message):
            # Rewind so the same event is read again on the next cycle.
            from confluent_kafka import TopicPartition
            kafka.seek(TopicPartition(message.topic(), message.partition(), message.offset()))
            break
        kafka.commit(message=message, asynchronous=False)
        handled += 1
    return handled


def catch_up(since):
    """Invoices live payments succeeded since `since` that have none (operator command, idempotent)."""
    with transaction('payments') as conn:
        rows = conn.execute('''SELECT p.payment_id FROM payments.payments p
            LEFT JOIN payments.invoices i USING(payment_id)
            WHERE i.invoice_id IS NULL AND p.status IN ('SUCCEEDED','REFUNDED') AND p.owner_user_id IS NOT NULL
              AND p.created_at>=%s ORDER BY p.payment_id''', (since,)).fetchall()
    for row in rows:
        invoicing.record_payment({'event_id': str(uuid5(NAMESPACE_URL, f'catch-up:{row["payment_id"]}')),
                                  'event_type': 'payment.succeeded', 'payload': {'payment_id': row['payment_id']}})
    return len(rows)


def main():
    os.environ['COMMERCE_PROCESS'] = 'worker'
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--once', action='store_true', help='one cycle, then exit')
    parser.add_argument('--catch-up-since', type=datetime.fromisoformat, metavar='ISO_DATE',
                        help='invoice live payments succeeded since this date that have no invoice, then exit')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.catch_up_since:
        print(json.dumps({'payments_invoiced': catch_up(args.catch_up_since)}))
        store = InvoiceStore.from_env()
        while invoicing.render_due(store, 25):
            pass
        return
    kafka = consumer() if env().get('KAFKA_ENABLED') == '1' else None
    store = None
    while True:
        state = 'consuming' if kafka else 'kafka-disabled'
        try:
            if kafka:
                consume(kafka)
            store = store or InvoiceStore.from_env()
            invoicing.render_due(store)
        except StoreUnavailable as exc:
            state = 'store-unavailable'
            LOG.error('Invoice storage unavailable: %s', exc)
        except Exception as exc:  # noqa: BLE001 -- process recovery loop
            state = 'degraded'
            LOG.error('Invoice cycle failed: %s', type(exc).__name__)
        try:
            invoicing.heartbeat(state)
        except Exception:  # noqa: BLE001 -- database down: the healthcheck reports it
            LOG.error('Heartbeat failed')
        if args.once:
            if kafka:
                kafka.close()
            return
        time.sleep(1)


if __name__ == '__main__':
    main()
