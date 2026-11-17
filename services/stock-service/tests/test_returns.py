"""Product returns (step 9): refund amount, ownership and refusals before any database write."""
import pytest
from fastapi import HTTPException

from market_common.common import RemoteError
from stock_service.schemas.stock import ReturnDecision, ReturnRequest
from stock_service.services import returns

CONTEXT = {'auth_user_id': 7, 'total_cents': 27000, 'status': 'DELIVERED',
           'items': [{'product_id': 1, 'quantity': 2, 'unit_price_cents': 10000},
                     {'product_id': 2, 'quantity': 1, 'unit_price_cents': 10000}]}  # 300 EUR of lines, 30 EUR promo


def error(call):
    with pytest.raises(HTTPException) as caught:
        call()
    return caught.value.status_code, caught.value.detail['code']


def test_refund_is_the_paid_price_net_of_the_promotion_in_proportion():
    assert returns.refund_amount([{'quantity': 1, 'unit_price_cents': 10000}], CONTEXT) == 9000
    full = [{'quantity': 2, 'unit_price_cents': 10000}, {'quantity': 1, 'unit_price_cents': 10000}]
    assert returns.refund_amount(full, CONTEXT) == 27000  # the whole order: exactly what was paid
    assert returns.refund_amount(full, {**CONTEXT, 'total_cents': 40000}) == 30000  # never more than the lines


def test_shipping_fee_is_not_part_of_the_lines_refund():
    with_fee = {**CONTEXT, 'total_cents': 27590, 'shipping_cents': 590}
    full = [{'quantity': 2, 'unit_price_cents': 10000}, {'quantity': 1, 'unit_price_cents': 10000}]
    assert returns.refund_amount([{'quantity': 1, 'unit_price_cents': 10000}], with_fee) == 9000
    assert returns.refund_amount(full, with_fee) + returns.shipping_refund(with_fee, True) == 27590  # all that was paid


def test_shipping_fee_comes_back_only_with_the_whole_order():
    with_fee = {**CONTEXT, 'total_cents': 27590, 'shipping_cents': 590}
    assert returns.shipping_refund(with_fee, False) == 0
    assert returns.shipping_refund(with_fee, True) == 590
    assert returns.shipping_refund(CONTEXT, True) == 0  # orders before the rate paid no fee


def test_another_customer_cannot_return_the_order(monkeypatch):
    monkeypatch.setattr(returns.orders, 'order_context', lambda oid: CONTEXT)
    monkeypatch.setattr(returns, 'transaction', lambda *a: pytest.fail('no database access for a stranger'))
    body = ReturnRequest(order_id=5, reason='Ne convient pas', items=[{'product_id': 1, 'quantity': 1}])
    assert error(lambda: returns.create(body, {'user_id': 8, 'roles': ['customer']})) == (404, 'NOT_FOUND')


def test_a_product_not_shipped_in_the_order_is_refused(monkeypatch):
    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False
    monkeypatch.setattr(returns.orders, 'order_context', lambda oid: CONTEXT)
    monkeypatch.setattr(returns, 'transaction', lambda *a: Conn())
    monkeypatch.setattr(returns.repo, 'parcels_of', lambda conn, oid: {1: [11]})
    monkeypatch.setattr(returns.repo, 'insert', lambda *a: pytest.fail('nothing inserted'))
    body = ReturnRequest(order_id=5, reason='Erreur de commande', items=[{'product_id': 99, 'quantity': 1}])
    assert error(lambda: returns.create(body, {'user_id': 7, 'roles': ['customer']})) == (422, 'PRODUCT_NOT_IN_ORDER')


def test_a_rejection_needs_its_reason():
    assert error(lambda: returns.decide(3, ReturnDecision(approve=False), {'user_id': 1, 'roles': ['admin']})) == \
        (422, 'REJECTION_REASON_REQUIRED')


def test_a_payment_outage_keeps_the_return_received_and_records_why(monkeypatch):
    recorded = {}

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False
    monkeypatch.setattr(returns, 'transaction', lambda *a: Conn())
    monkeypatch.setattr(returns.repo, 'by_id', lambda conn, rid: {'status': 'RECEIVED', 'order_id': 5})
    monkeypatch.setattr(returns.repo, 'lines', lambda conn, rid: [{'quantity': 1, 'unit_price_cents': 10000}])
    monkeypatch.setattr(returns.repo, 'completes_order', lambda conn, oid, rid: False)
    monkeypatch.setattr(returns.orders, 'order_context', lambda oid: CONTEXT)
    monkeypatch.setattr(returns.payments, 'for_order', lambda oid: {'payment_id': 77})

    def outage(*args):
        raise RemoteError(503)
    monkeypatch.setattr(returns.payments, 'refund', outage)
    monkeypatch.setattr(returns.repo, 'record_refund_error', lambda conn, rid, code: recorded.update(code=code))
    monkeypatch.setattr(returns.repo, 'set_status', lambda *a, **k: pytest.fail('not refunded'))
    with pytest.raises(RemoteError):
        returns.refund(3, {'user_id': 1, 'roles': ['admin']})
    assert recorded == {'code': 'UPSTREAM_UNAVAILABLE'}
