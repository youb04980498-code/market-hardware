"""Simulated warehouse and carrier (step 5): deterministic choices, delays, and order notifications."""
from collections import Counter

import pytest

from market_common.common import RemoteError
from stock_service.services import shipments


def parcel(status, attempts=0, failure_rate=0.03, shipment_id=42, transit_days=3):
    return {'shipment_id': shipment_id, 'status': status, 'delivery_attempts': attempts, 'failure_rate': failure_rate,
            'warehouse_name': 'Lyon Saint-Exupery', 'transit_days': transit_days, 'service_level': 'STANDARD'}


@pytest.mark.parametrize('current,expected', [('PENDING', 'PICKING'), ('PICKING', 'PACKED'), ('PACKED', 'SHIPPED'),
                                              ('SHIPPED', 'IN_TRANSIT'), ('IN_TRANSIT', 'OUT_FOR_DELIVERY')])
def test_simulation_follows_the_delivery_path(current, expected):
    assert shipments.simulate(parcel(current))[0] == expected


def test_simulation_is_deterministic_and_fails_at_the_carrier_rate():
    assert shipments.simulate(parcel('OUT_FOR_DELIVERY', 1))[:3] == shipments.simulate(parcel('OUT_FOR_DELIVERY', 1))[:3]
    outcomes = Counter(shipments.simulate(parcel('OUT_FOR_DELIVERY', 1, 0.2, sid))[0] for sid in range(5000))
    assert set(outcomes) == {'DELIVERED', 'DELIVERY_FAILED'}
    assert 0.17 < outcomes['DELIVERY_FAILED'] / 5000 < 0.23
    assert shipments.simulate(parcel('OUT_FOR_DELIVERY', 1, 0.0))[0] == 'DELIVERED'


def test_failed_delivery_is_retried_once_then_returned():
    assert shipments.simulate(parcel('DELIVERY_FAILED', 1))[0] == 'OUT_FOR_DELIVERY'
    assert shipments.simulate(parcel('DELIVERY_FAILED', 2))[0] == 'RETURNED'


def test_transit_lasts_longer_and_final_states_are_not_scheduled():
    assert shipments.steps_before_next('IN_TRANSIT', 3) == 3
    assert shipments.steps_before_next('PICKING', 3) == 1
    assert all(shipments.steps_before_next(s, 3) is None for s in ('DELIVERED', 'RETURNED', 'CANCELLED'))


def test_no_schedule_when_the_simulation_is_off(monkeypatch):
    monkeypatch.setenv('LOGISTICS_SIMULATION', '0')
    rng = shipments.simulate(parcel('PENDING'))[3]
    assert shipments.due_after('PICKING', parcel('PICKING'), rng) is None


def test_tracking_number_is_stable():
    assert shipments.tracking_number(parcel('PACKED', shipment_id=12345)) == 'MHS0000012345'


class _Rows:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self.store

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize('failure,cleared,error', [(None, True, None), (RemoteError(409, 'ORDER_NOT_FULFILLABLE'), True,
                                                   'ORDER_NOT_FULFILLABLE'), (RemoteError(503), False, None)])
def test_order_notification_is_kept_until_orders_answers(monkeypatch, failure, cleared, error):
    calls, store = [], {}
    monkeypatch.setattr(shipments, 'transaction', lambda *a: _Rows(store))
    monkeypatch.setattr(shipments.repo, 'pending_sync', lambda conn, limit, sid=None: [{'shipment_id': 7, 'order_id': 70, 'order_sync': 'SHIPPED'}])
    monkeypatch.setattr(shipments.repo, 'synced', lambda conn, sid, status, err: store.update(cleared=(sid, status, err)))

    def notify(order_id, status):
        calls.append((order_id, status))
        if failure:
            raise failure
    monkeypatch.setattr(shipments.orders, 'fulfilment', notify)
    notified = shipments.sync_pending(deadline=float('inf'))
    assert calls == [(70, 'SHIPPED')]
    assert ('cleared' in store) == cleared
    if cleared:
        assert store['cleared'] == (7, 'SHIPPED', error)
    assert notified == (1 if failure is None else 0)


def test_a_refused_simulated_step_does_not_block_the_queue(monkeypatch):
    import psycopg
    due = [dict(parcel('PICKING', shipment_id=1), warehouse_name='Lyon'), dict(parcel('PENDING', shipment_id=2))]
    parked, moved = [], []
    monkeypatch.setattr(shipments, 'transaction', lambda *a: _Rows({}))
    monkeypatch.setattr(shipments.repo, 'next_due', lambda conn: due.pop(0) if due else None)
    monkeypatch.setattr(shipments.repo, 'park', lambda conn, sid: parked.append(sid))
    monkeypatch.setattr(shipments, 'sync_pending', lambda deadline: 0)

    def move(conn, p, target, *args, **kwargs):
        if p['shipment_id'] == 1:
            raise psycopg.errors.CheckViolation('Parcel cannot be packed before every line is picked')
        moved.append((p['shipment_id'], target))
    monkeypatch.setattr(shipments, '_move', move)
    assert shipments.tick() == {'advanced': 1, 'orders_notified': 0}
    assert parked == [1] and moved == [(2, 'PICKING')]
