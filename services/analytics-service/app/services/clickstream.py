"""Clickstream ingestion (step 8, ADR 0017): storefront events -> Kafka topic market.clickstream.v1.

Best effort by design: behavioural analytics must never slow down or break the storefront. Events are handed
to the Kafka producer without waiting for the acknowledgement; if Kafka is unreachable or the local queue is
full they are counted as dropped and the call still succeeds. The user id is taken from a valid access token
(signature and expiry checked locally, no call to Auth), never from the browser.
"""
import json
import logging
from datetime import UTC, datetime, timedelta

from prometheus_client import Counter

from market_analytics.config import env
from market_common.common import decode_access

from ..exceptions.errors import fail

LOG = logging.getLogger('clickstream')
EVENTS = Counter('market_clickstream_events_total', 'Clickstream events received', ['event_type', 'outcome'])
FUTURE = timedelta(minutes=10)
PAST = timedelta(hours=24)
_producer = {'instance': None, 'servers': None}


def topic() -> str:
    return env().get('CLICKSTREAM_TOPIC', 'market.clickstream.v1')


def producer():
    servers = env().get('KAFKA_BOOTSTRAP_SERVERS', '')
    if not servers:
        return None
    if _producer['instance'] is None or _producer['servers'] != servers:
        from confluent_kafka import Producer
        _producer.update(servers=servers, instance=Producer({
            'bootstrap.servers': servers, 'client.id': 'market-clickstream', 'acks': '1', 'linger.ms': 20,
            'message.timeout.ms': 5000, 'queue.buffering.max.messages': 100000, 'log_level': 0}))
    return _producer['instance']


def user_from(authorization: str | None):
    if not authorization or not authorization.lower().startswith('bearer '):
        return None
    try:
        claims = decode_access(authorization.split(' ', 1)[1])
        return int(claims['sub']) if claims.get('type') == 'access' else None
    except Exception:  # noqa: BLE001 -- an expired token only makes the event anonymous
        return None


def envelope(event, user_id, received_at, source='storefront') -> dict:
    return {'event_id': str(event.event_id), 'event_type': event.event_type, 'version': 1,
            'session_id': str(event.session_id), 'user_id': user_id,
            'occurred_at': event.occurred_at.astimezone(UTC).isoformat(), 'received_at': received_at.isoformat(),
            'source': source, 'product_id': event.product_id, 'quantity': event.quantity,
            'unit_price_cents': event.unit_price_cents, 'order_id': event.order_id}


def ingest(batch, authorization: str | None) -> dict:
    received_at = datetime.now(UTC)
    for event in batch.events:
        if not received_at - PAST <= event.occurred_at <= received_at + FUTURE:
            fail(422, 'INVALID_EVENT_TIME', 'occurred_at must be within the last 24 hours (clock skew up to 10 min)')
    user_id = user_from(authorization)
    client = producer()
    accepted = dropped = 0
    for event in batch.events:
        message = envelope(event, user_id, received_at)
        try:
            if client is None:
                raise BufferError('Kafka disabled')
            client.produce(topic(), key=message['session_id'], value=json.dumps(message).encode())
            accepted += 1
            EVENTS.labels(event.event_type, 'accepted').inc()
        except (BufferError, Exception) as exc:  # noqa: BLE001 -- best effort: never fail the storefront
            dropped += 1
            EVENTS.labels(event.event_type, 'dropped').inc()
            LOG.warning('Clickstream event dropped: %s', type(exc).__name__)
    if client is not None:
        client.poll(0)  # serve delivery callbacks without blocking
    return {'accepted': accepted, 'dropped': dropped}


def period(start, end):
    """[start, end) in UTC days, 30 days by default, at most 400."""
    end = end or (datetime.now(UTC).date() + timedelta(days=1))
    start = start or end - timedelta(days=30)
    if start >= end or (end - start).days > 400:
        fail(422, 'INVALID_PERIOD', 'The period must be 1 to 400 days long')
    return (datetime.combine(start, datetime.min.time(), UTC), datetime.combine(end, datetime.min.time(), UTC))


def funnel(start, end, limit=20) -> dict:
    """Daily shopping funnel, totals and the latest abandoned carts over the period."""
    from ..core.database import serving
    from ..repositories import clickstream as repo
    begins, ends = period(start, end)
    with serving() as conn:
        days = repo.daily(conn, begins, ends)
        carts = repo.abandoned(conn, begins, ends, limit)
    keys = ['sessions', 'product_views', 'cart_sessions', 'checkout_sessions', 'orders', 'abandoned_carts',
            'abandoned_value_cents']
    total = {k: sum(int(d[k] or 0) for d in days) for k in keys}
    total['abandonment_rate'] = round(total['abandoned_carts'] / total['cart_sessions'], 4) if total['cart_sessions'] else None
    total['conversion_rate'] = round(total['orders'] / total['sessions'], 4) if total['sessions'] else None
    return {'period': {'start': begins.date().isoformat(), 'end': ends.date().isoformat(), 'end_exclusive': True},
            'total': total,
            'days': [{**{k: int(d[k] or 0) for k in keys}, 'day': d['day'].isoformat(), 'source': d['source']} for d in days],
            'abandoned_carts': carts}
