"""Notification worker (step 21, ADR 0027): invoice.ready -> confirmation e-mail with the invoice PDF (Mailpit).

Payments-owned process (market_payments_api role). Each cycle:
  1. consumes market.payments.v1 and keeps invoice.ready only; the Kafka offset is committed after the delivery
     row is committed (inbox + one delivery per invoice: a replayed event never sends a second e-mail);
  2. sends the due PENDING deliveries by SMTP, with retries and a growing delay, FAILED after 10 attempts;
  3. writes its heartbeat to monitoring.worker_status (compose healthcheck).
A new consumer group starts at the end of the topic (NOTIFICATION_START_OFFSET=latest).
"""
import argparse
import json
import logging
import os
import time

from market_common.common import env
from payment_service.clients.invoice_store import InvoiceStore, StoreUnavailable
from payment_service.clients.mailer import Mailer
from payment_service.services import notifications

LOG = logging.getLogger('notification-worker')
TOPIC = 'market.payments.v1'
GROUP = 'market-notification-worker'


def consumer():
    from confluent_kafka import Consumer
    config = env()
    instance = Consumer({'bootstrap.servers': config.get('KAFKA_BOOTSTRAP_SERVERS', '127.0.0.1:9092'),
                         'group.id': GROUP, 'enable.auto.commit': False,
                         'auto.offset.reset': config.get('NOTIFICATION_START_OFFSET', 'latest'),
                         'client.id': 'market-notification-worker', 'log_level': 0})
    instance.subscribe([TOPIC])
    return instance


def handle(message):
    """True when the message is settled (processed, irrelevant or malformed); False to retry it."""
    try:
        document = json.loads(message.value())
        if document.get('event_type') != 'invoice.ready':
            return True
        int(document['payload']['invoice_id'])
        int(document['payload']['order_id'])
    except (TypeError, ValueError, KeyError, AttributeError):
        LOG.error('Skipping malformed event at offset %s', message.offset())
        return True
    try:
        notifications.record_invoice_ready(document)
        return True
    except Exception as exc:  # noqa: BLE001 -- Orders or the database unavailable: keep the offset, retry later
        LOG.warning('Invoice event not recorded yet: %s', type(exc).__name__)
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
            from confluent_kafka import TopicPartition
            kafka.seek(TopicPartition(message.topic(), message.partition(), message.offset()))
            break
        kafka.commit(message=message, asynchronous=False)
        handled += 1
    return handled


def main():
    os.environ['COMMERCE_PROCESS'] = 'worker'
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--once', action='store_true', help='one cycle, then exit')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    kafka = consumer() if env().get('KAFKA_ENABLED') == '1' else None
    store, mailer = None, Mailer()
    while True:
        state = 'consuming' if kafka else 'kafka-disabled'
        try:
            if kafka:
                consume(kafka)
            store = store or InvoiceStore.from_env()
            notifications.send_due(store, mailer)
        except StoreUnavailable as exc:
            state = 'store-unavailable'
            LOG.error('Invoice storage unavailable: %s', exc)
        except Exception as exc:  # noqa: BLE001 -- process recovery loop
            state = 'degraded'
            LOG.error('Notification cycle failed: %s', type(exc).__name__)
        try:
            notifications.heartbeat(state)
        except Exception:  # noqa: BLE001 -- database down: the healthcheck reports it
            LOG.error('Heartbeat failed')
        if args.once:
            if kafka:
                kafka.close()
            return
        time.sleep(1)


if __name__ == '__main__':
    main()
