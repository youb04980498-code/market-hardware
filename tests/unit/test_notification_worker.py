"""Step 21: the notification worker keeps invoice.ready only and commits a Kafka offset once the delivery exists."""
import json

from notification_worker import main as worker


class Message:
    def __init__(self, value, offset):
        self._value, self._offset = value, offset

    def value(self):
        return self._value

    def offset(self):
        return self._offset

    def topic(self):
        return worker.TOPIC

    def partition(self):
        return 0

    def error(self):
        return None


class Kafka:
    def __init__(self, messages):
        self.messages, self.commits, self.seeks = list(messages), [], []

    def poll(self, timeout):
        return self.messages.pop(0) if self.messages else None

    def commit(self, message, asynchronous):
        self.commits.append(message.offset())

    def seek(self, partition):
        self.seeks.append(partition.offset)


def event(kind, payload):
    return json.dumps({'event_id': '00000000-0000-0000-0000-000000000001', 'event_type': kind,
                       'payload': payload}).encode()


def test_payment_events_are_settled_without_touching_the_database(monkeypatch):
    monkeypatch.setattr(worker.notifications, 'record_invoice_ready',
                        lambda document: (_ for _ in ()).throw(AssertionError('must not be called')))
    kafka = Kafka([Message(event('payment.succeeded', {'payment_id': 1}), 1),
                   Message(event('payment.refunded', {'payment_id': 1}), 2)])
    assert worker.consume(kafka) == 2 and kafka.commits == [1, 2]


def test_invoice_ready_is_recorded_then_committed(monkeypatch):
    seen = []
    monkeypatch.setattr(worker.notifications, 'record_invoice_ready', lambda document: seen.append(document))
    kafka = Kafka([Message(event('invoice.ready', {'invoice_id': 7, 'order_id': 501}), 4)])
    assert worker.consume(kafka) == 1 and kafka.commits == [4] and len(seen) == 1


def test_orders_outage_rereads_the_event(monkeypatch):
    def unavailable(document):
        raise RuntimeError('UPSTREAM_UNAVAILABLE')

    monkeypatch.setattr(worker.notifications, 'record_invoice_ready', unavailable)
    kafka = Kafka([Message(event('invoice.ready', {'invoice_id': 7, 'order_id': 501}), 9)])
    assert worker.consume(kafka) == 0 and kafka.commits == [] and kafka.seeks == [9]


def test_malformed_invoice_event_is_skipped(monkeypatch):
    monkeypatch.setattr(worker.notifications, 'record_invoice_ready', lambda document: None)
    kafka = Kafka([Message(b'{oops', 1), Message(event('invoice.ready', {'invoice_id': 'x'}), 2)])
    assert worker.consume(kafka) == 2 and kafka.commits == [1, 2]
