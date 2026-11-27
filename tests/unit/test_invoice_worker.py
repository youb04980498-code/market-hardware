"""Step 20: the invoice worker commits a Kafka offset only once the event is recorded, and re-reads it otherwise."""
import json

from invoice_worker import main as worker


class Message:
    def __init__(self, value, offset=10):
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
        assert asynchronous is False
        self.commits.append(message.offset())

    def seek(self, partition):
        self.seeks.append(partition.offset)


def event(payment_id, kind='payment.succeeded'):
    return json.dumps({'event_id': f'00000000-0000-0000-0000-{payment_id:012d}', 'event_type': kind,
                       'payload': {'payment_id': payment_id}}).encode()


def test_recorded_events_are_committed(monkeypatch):
    seen = []
    monkeypatch.setattr(worker.invoicing, 'record_payment', lambda document: seen.append(document['event_id']))
    kafka = Kafka([Message(event(1), 1), Message(event(2), 2)])
    assert worker.consume(kafka) == 2
    assert kafka.commits == [1, 2] and kafka.seeks == [] and len(seen) == 2


def test_database_outage_keeps_the_offset_and_rereads_the_event(monkeypatch):
    def unavailable(document):
        raise ConnectionError('database down')

    monkeypatch.setattr(worker.invoicing, 'record_payment', unavailable)
    kafka = Kafka([Message(event(1), 5), Message(event(2), 6)])
    assert worker.consume(kafka) == 0
    assert kafka.commits == [] and kafka.seeks == [5]


def test_malformed_events_are_skipped_not_retried_forever(monkeypatch):
    monkeypatch.setattr(worker.invoicing, 'record_payment', lambda document: None)
    kafka = Kafka([Message(b'not json', 3), Message(b'{"payload": {}}', 4), Message(event(9), 5)])
    assert worker.consume(kafka) == 3
    assert kafka.commits == [3, 4, 5]


def test_budget_bounds_one_cycle(monkeypatch):
    monkeypatch.setattr(worker.invoicing, 'record_payment', lambda document: None)
    kafka = Kafka([Message(event(i), i) for i in range(1, 11)])
    assert worker.consume(kafka, budget=4) == 4
    assert len(kafka.messages) == 6
