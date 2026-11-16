"""Order status driven by logistics (step 5): forward only, idempotent, refused outside PAID/SHIPPED/DELIVERED."""
import pytest
from fastapi import HTTPException

from orders_service.services import fulfilment


class _Order:
    def __init__(self, status):
        self.status, self.moves = status, []

    def __call__(self, *args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def order(monkeypatch):
    def make(status):
        state = _Order(status)
        monkeypatch.setattr(fulfilment, 'transaction', state)
        monkeypatch.setattr(fulfilment.orders, 'lock_status', lambda conn, oid: {'status': state.status} if state.status else None)
        monkeypatch.setattr(fulfilment.orders, 'set_status', lambda conn, oid, s: state.moves.append(s))
        return state
    return make


@pytest.mark.parametrize('current,notice,moves,final', [
    ('PAID', 'SHIPPED', ['SHIPPED'], 'SHIPPED'),
    ('SHIPPED', 'DELIVERED', ['DELIVERED'], 'DELIVERED'),
    ('PAID', 'DELIVERED', ['SHIPPED', 'DELIVERED'], 'DELIVERED'),  # SHIPPED notice not acknowledged yet
    ('SHIPPED', 'SHIPPED', [], 'SHIPPED'),  # repeated notice
    ('DELIVERED', 'SHIPPED', [], 'DELIVERED'),  # late notice never moves backwards
])
def test_logistics_moves_the_order_forward_only(order, current, notice, moves, final):
    state = order(current)
    assert fulfilment.record(5, notice) == {'order_id': 5, 'status': final}
    assert state.moves == moves


@pytest.mark.parametrize('current', ['PENDING', 'STOCK_RESERVED', 'PAYMENT_FAILED', 'CANCELLED', 'REFUNDED'])
def test_order_outside_logistics_is_refused(order, current):
    state = order(current)
    with pytest.raises(HTTPException) as refused:
        fulfilment.record(5, 'SHIPPED')
    assert (refused.value.status_code, refused.value.detail['code']) == (409, 'ORDER_NOT_FULFILLABLE')
    assert state.moves == []


def test_unknown_order_is_not_found(order):
    order(None)
    with pytest.raises(HTTPException) as missing:
        fulfilment.record(5, 'DELIVERED')
    assert missing.value.status_code == 404
