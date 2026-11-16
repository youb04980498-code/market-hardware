"""Clickstream from the storefront to the abandoned-cart alert, through the real gateway (step 8).

Requires the analytics profile: analytics (ingestion), Kafka, clickstream-worker and click-generator (its traffic
advances Spark's event-time watermark). Run the worker with a short session gap for this test, e.g.
CLICKSTREAM_SESSION_GAP="2 minutes" CLICKSTREAM_WATERMARK="1 minute"; with the 30-minute default the session
only closes about 40 minutes after its last event.
"""
import time
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from dotenv import dotenv_values
from test_phase4 import commerce as commerce  # noqa: PLC0414 -- pytest fixture re-export
from test_phase4 import request

from market_common.common import ROOT


def analytics_db():
    c = dotenv_values(ROOT / '.env')
    return psycopg.connect(host='127.0.0.1', dbname='market_analytics', user=c['POSTGRES_USER'],
                           password=c['POSTGRES_PASSWORD'])


def click(session, kind, **fields):
    return {'event_id': str(uuid4()), 'event_type': kind, 'session_id': session,
            'occurred_at': datetime.now(UTC).isoformat(), **fields}


def test_ingestion_refuses_personal_data_and_the_funnel_is_staff_only(commerce):
    session = str(uuid4())
    refused = request('POST', '/api/analytics/events', body={'events': [click(session, 'checkout_start', email='a@b.c')]},
                      expected=(422,)).json()
    assert refused['error']['code'] == 'INVALID_INPUT'
    request('GET', '/api/analytics/clickstream', commerce['tokens']['customer'], expected=(403,))
    history = request('GET', '/api/analytics/clickstream?start=2025-11-27&end=2025-12-02',
                      commerce['tokens']['admin']).json()
    if history['days']:  # volume history loaded
        assert {d['source'] for d in history['days']} == {'generated_history'}
        assert history['total']['abandoned_carts'] == history['total']['cart_sessions'] - history['total']['orders']


def test_an_abandoned_cart_becomes_a_session_an_alert_and_a_staff_view(commerce):
    session = str(uuid4())
    events = [click(session, 'product_view', product_id=1001),
              click(session, 'cart_add', product_id=1001, quantity=2, unit_price_cents=60000),
              click(session, 'cart_add', product_id=1002, quantity=1, unit_price_cents=5000),
              click(session, 'cart_remove', product_id=1002, quantity=1, unit_price_cents=5000),
              click(session, 'checkout_start')]
    accepted = request('POST', '/api/analytics/events', commerce['tokens']['customer'], {'events': events},
                       expected=(202,)).json()
    assert accepted == {'accepted': 5, 'dropped': 0}
    deadline, row = time.monotonic() + 600, None
    with analytics_db() as conn:
        while time.monotonic() < deadline and row is None:
            row = conn.execute('''SELECT abandoned, completed, cart_value_cents, reached_checkout, user_id, product_views
                FROM clickstream_sessions WHERE session_id=%s''', (session,)).fetchone()
            conn.rollback()
            time.sleep(5)
        assert row is not None, 'session not closed by the clickstream worker (is the generator running?)'
        assert row == (True, False, 120000, True, commerce['users']['customer']['user_id'], 1)
        items = conn.execute('SELECT product_id, quantity, unit_price_cents FROM abandoned_cart_items WHERE session_id=%s',
                             (session,)).fetchall()
        alert = conn.execute("SELECT type, status FROM operational_alerts WHERE identity=%s",
                             ('CART_ABANDONED:' + session,)).fetchone()
    assert items == [(1001, 2, 60000)]  # the removed line is not part of the abandoned cart
    assert alert == ('CART_ABANDONED', 'ACTIVE')
    funnel = request('GET', '/api/analytics/clickstream?limit=200', commerce['tokens']['admin']).json()
    assert session in {c['session_id'] for c in funnel['abandoned_carts']}
    alerts = request('GET', '/api/analytics/alerts?status=ACTIVE&limit=500', commerce['tokens']['admin']).json()
    assert any(a['identity'] == 'CART_ABANDONED:' + session for a in alerts['items'])
