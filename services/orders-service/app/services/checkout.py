"""Order creation, listing and cancellation. Checkout is idempotent per (user, Idempotency-Key)."""
from market_common.common import correlation, fingerprint

from ..clients import inventory, payments
from ..core.config import testing_enabled
from ..core.database import transaction
from ..exceptions.errors import fail, testing_disabled
from ..repositories import checkout, orders, sagas
from . import pricing, saga
from .read_model import read_order


def validate_cart(body):
    result = pricing.snapshot(body)
    availability = inventory.availability(pricing.stock_lines(result['items']))
    return {**result, 'availability': availability, 'valid': all(line['sufficient'] for line in availability)}


def configure_test_plan(plan):
    if not testing_enabled():
        testing_disabled()
    with transaction() as conn:
        checkout.insert_test_plan(conn, plan)
    return {'status': 'configured'}


def resume_test(order_id, user):
    if not testing_enabled():
        testing_disabled()
    with transaction() as conn:
        sagas.resume_after_fault(conn, order_id)
    saga.drive(order_id)
    return read_order(order_id, user)


def create(body, idempotency_key, user):
    """Returns (order view, complete). Crash scenarios run only in the separate worker, never in the API."""
    payload = body.model_dump()
    payload['items'] = sorted(payload['items'], key=lambda i: i['product_id'])
    request_hash = fingerprint(payload)
    with transaction() as conn:
        prior = checkout.prior(conn, user['user_id'], idempotency_key)
    if prior:
        if prior['request_hash'] != request_hash:
            fail(409, 'IDEMPOTENCY_CONFLICT', 'Idempotency key identifies a different checkout')
        result = read_order(prior['order_id'], user)
        return result, True
    snapshot = pricing.snapshot(body)  # No SQL locks/transaction is held during this HTTP call.
    with transaction(idempotency_key) as conn:
        checkout.key_lock(conn, user['user_id'], idempotency_key)
        prior = checkout.prior(conn, user['user_id'], idempotency_key)
        if prior:
            if prior['request_hash'] != request_hash:
                fail(409, 'IDEMPOTENCY_CONFLICT', 'Idempotency key identifies a different checkout')
            oid = prior['order_id']
        else:
            customer_id = orders.upsert_customer(conn, user)
            oid = orders.insert_pending(conn, customer_id, user['user_id'], idempotency_key, snapshot['total_cents'], snapshot['currency'])
            for line in snapshot['items']:
                orders.insert_item(conn, oid, line)
            checkout.insert(conn, user['user_id'], idempotency_key, request_hash, oid)
            plan = checkout.test_plan(conn, user['user_id'], idempotency_key)
            from opentelemetry.propagate import inject
            carrier = {}
            inject(carrier)
            sagas.insert(conn, oid, correlation(), plan['simulation'] if plan else 'success', plan['fault'] if plan else None,
                         plan['reservation_ttl'] if plan else 900, carrier.get('traceparent'))
    result = read_order(oid, user, True)
    if not result['saga']['fault'] or not result['saga']['fault'].startswith('crash_'):
        saga.drive(oid)
    result = read_order(oid, user)
    return result, False


def validate_page(page, page_size):
    if not 1 <= page_size <= 100 or not 1 <= page <= 10000:
        fail(422, 'INVALID_PAGE', 'Invalid pagination')


def page(page, page_size, auth_user_id):
    validate_page(page, page_size)
    with transaction() as conn:
        total, rows = orders.page(conn, auth_user_id, page_size, (page-1)*page_size)
        return {'items': rows, 'total': total, 'page': page, 'page_size': page_size}


def cancel(order_id, user):
    read_order(order_id, user)
    with transaction() as conn:
        current = sagas.lock(conn, order_id)
        order = orders.lock_status(conn, order_id)
        if order['status'] == 'CANCELLED':
            pass
        elif not current or current['step'] in ('FINALIZE', 'DONE') or order['status'] not in ('PENDING', 'STOCK_RESERVED'):
            fail(409, 'CANCELLATION_NOT_ALLOWED', 'Finalized orders require an authorized refund')
        else:
            sagas.request_cancel(conn, order_id)
    saga.drive(order_id)
    return read_order(order_id, user)


def resume(order_id):
    saga.drive(order_id)
    return read_order(order_id)


def expiry_decision(order_id):
    with transaction() as conn:
        current = sagas.lock(conn, order_id)
        if current is None:
            return {'safe_to_release': False}  # Historical fixture reservations have no expiry.
        if current['step'] == 'RESERVE':
            # This persisted decision fences any concurrent RESERVE -> PAY advancement.
            sagas.mark_reservation_expired(conn, order_id)
            return {'safe_to_release': True}
        return {'safe_to_release': current['step'] in ('RELEASE', 'REFUND_RELEASE', 'DONE')}


def reconcile_refund(order_id):
    payment = payments.for_order(order_id)
    if payment and payment['status'] == 'REFUNDED':
        with transaction(f'order:{order_id}:refund') as conn:
            orders.mark_refunded(conn, order_id)
    return {'status': 'reconciled'}
