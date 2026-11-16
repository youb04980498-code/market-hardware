"""Clickstream ingestion (step 8): contract, refusals, user from the token only, best effort when Kafka is down."""
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from analytics_service.main import app
from analytics_service.services import clickstream
from market_common.common import access_token

CONTRACT = json.loads((Path(__file__).resolve().parents[3] / 'contracts/events/market.clickstream.v1.schema.json')
                      .read_text(encoding='utf-8'))
VALIDATOR = Draft202012Validator(CONTRACT, format_checker=FormatChecker())


class FakeProducer:
    def __init__(self, broken=False):
        self.sent, self.broken = [], broken

    def produce(self, topic, key, value):
        if self.broken:
            raise BufferError('queue full')
        self.sent.append((topic, key, json.loads(value)))

    def poll(self, timeout):
        return 0


@pytest.fixture
def kafka(monkeypatch):
    fake = FakeProducer()
    monkeypatch.setattr(clickstream, 'producer', lambda: fake)
    return fake


def event(kind='cart_add', **patch):
    base = {'event_id': str(uuid4()), 'event_type': kind, 'session_id': str(uuid4()),
            'occurred_at': datetime.now(UTC).isoformat()}
    if kind in ('product_view', 'cart_add', 'cart_remove'):
        base['product_id'] = 1001
    if kind in ('cart_add', 'cart_remove'):
        base.update(quantity=2, unit_price_cents=18900)
    if kind == 'checkout_complete':
        base['order_id'] = 10200001
    return {**base, **patch}


def post(body, token=None):
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    return TestClient(app).post('/api/analytics/events', json=body, headers=headers)


def test_every_published_message_follows_the_contract(kafka):
    kinds = ['product_view', 'cart_add', 'cart_remove', 'checkout_start', 'checkout_complete']
    response = post({'events': [event(k) for k in kinds]})
    assert response.status_code == 202 and response.json() == {'accepted': 5, 'dropped': 0}
    for topic, key, message in kafka.sent:
        assert topic == 'market.clickstream.v1' and key == message['session_id']
        assert not list(VALIDATOR.iter_errors(message)), message
        assert message['user_id'] is None and message['source'] == 'storefront'


def test_the_user_comes_from_a_valid_token_never_from_the_body(kafka, monkeypatch):
    monkeypatch.setenv('JWT_SECRET', 'test-secret-with-enough-length-0123456789')
    token = access_token({'user_id': 77}, uuid4())
    assert post({'events': [event()]}, token).status_code == 202
    assert kafka.sent[-1][2]['user_id'] == 77
    assert post({'events': [event()]}, 'forged.token.value').status_code == 202
    assert kafka.sent[-1][2]['user_id'] is None
    refused = post({'events': [event(user_id=1)]})
    assert refused.status_code == 422


@pytest.mark.parametrize('body', [
    {'events': [event(email='client@example.com')]},           # personal data: unknown fields are refused
    {'events': [event('cart_add', unit_price_cents=None)]},    # a cart line without its price
    {'events': [event('product_view', product_id=None)]},
    {'events': [event('checkout_complete', order_id=None)]},
    {'events': [event('page_scroll')]},                         # not a known event type
    {'events': []},
    {'events': [event() for _ in range(51)]},                   # batches are bounded
])
def test_invalid_batches_are_refused_without_publishing(kafka, body):
    assert post(body).status_code == 422
    assert kafka.sent == []


@pytest.mark.parametrize('moment', [datetime.now(UTC) - timedelta(days=2), datetime.now(UTC) + timedelta(hours=1)])
def test_events_far_from_the_server_clock_are_refused(kafka, moment):
    response = post({'events': [event(occurred_at=moment.isoformat())]})
    assert (response.status_code, response.json()['error']['code']) == (422, 'INVALID_EVENT_TIME')
    assert kafka.sent == []


def test_kafka_outage_never_fails_the_storefront(monkeypatch):
    monkeypatch.setattr(clickstream, 'producer', lambda: FakeProducer(broken=True))
    assert post({'events': [event(), event('product_view')]}).json() == {'accepted': 0, 'dropped': 2}
    monkeypatch.setattr(clickstream, 'producer', lambda: None)
    assert post({'events': [event()]}).json() == {'accepted': 0, 'dropped': 1}
