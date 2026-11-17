"""Order creation, listing and cancellation. Checkout is idempotent per (user, Idempotency-Key)."""
import psycopg

from market_common.common import correlation, fingerprint

from ..clients import inventory, payments
from ..core.config import stock_precheck_enabled, testing_enabled
from ..core.database import transaction
from ..exceptions.errors import fail, testing_disabled
from ..repositories import checkout, orders, promos, sagas
from . import limits, pricing, promotions, saga, shipping
from .read_model import read_order


def priced(body, user):
    """Price snapshot, server-calculated promotion and shipping fee: total = subtotal - discount + shipping."""
    result = pricing.snapshot(body)
    promo = promotions.quote(body.promo_code, result, user) if body.promo_code else None
    discount = promo['discount_cents'] if promo else 0
    fees = shipping.apply(result['total_cents'], discount, promo)
    return {**result, 'subtotal_cents': result['total_cents'], 'discount_cents': discount, **fees,
            'total_cents': result['total_cents'] - discount + fees['shipping_cents'], 'promo': promo}


def validate_cart(body, user):
    result = priced(body, user)
    availability = inventory.availability(pricing.stock_lines(result['items']))
    promo = result.pop('promo')
    return {**result, 'promo_code': promo['code'] if promo else None,
            'availability': availability, 'valid': all(line['sufficient'] for line in availability)}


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
    if payload['promo_code'] is None:
        del payload['promo_code']  # Same fingerprint as checkouts recorded before promotion codes existed.
    payload['items'] = sorted(payload['items'], key=lambda i: i['product_id'])
    request_hash = fingerprint(payload)
    with transaction() as conn:
        prior = checkout.prior(conn, user['user_id'], idempotency_key)
    if prior:
        if prior['request_hash'] != request_hash:
            fail(409, 'IDEMPOTENCY_CONFLICT', 'Idempotency key identifies a different checkout')
        result = read_order(prior['order_id'], user)
        return result, True
    snapshot = priced(body, user)  # No SQL locks/transaction is held during these HTTP calls.
    if stock_precheck_enabled():
        sold_out(body)  # after cart validation: an unpublished product stays a 422, not a stock problem
    try:
        oid = record(body, idempotency_key, user, request_hash, snapshot)
    except (psycopg.errors.UniqueViolation, psycopg.errors.CheckViolation) as exc:
        limits.database_refusal(exc)
        shipping.database_refusal(exc)
        promotions.database_refusal(exc)
    result = read_order(oid, user, True)
    if not result['saga']['fault'] or not result['saga']['fault'].startswith('crash_'):
        saga.drive(oid)
    result = read_order(oid, user)
    return result, False


def sold_out(body):
    """Fast refusal before any order or Saga is created (Inventory serves availability from its Redis cache).

    Not a guarantee: two buyers can both pass for the last unit; the stock reservation of the Saga
    remains the arbiter and the loser is compensated as before."""
    lines = [{'product_id': i.product_id, 'warehouse_id': body.warehouse_id, 'quantity': i.quantity} for i in body.items]
    if not all(line['sufficient'] for line in inventory.availability(lines)):
        fail(409, 'OUT_OF_STOCK', 'At least one product is sold out in this warehouse')


def record(body, idempotency_key, user, request_hash, snapshot):
    """One transaction: order, lines, promotion use (consumed atomically by the database) and Saga."""
    with transaction(idempotency_key) as conn:
        checkout.key_lock(conn, user['user_id'], idempotency_key)
        prior = checkout.prior(conn, user['user_id'], idempotency_key)
        if prior:
            if prior['request_hash'] != request_hash:
                fail(409, 'IDEMPOTENCY_CONFLICT', 'Idempotency key identifies a different checkout')
            oid = prior['order_id']
        else:
            customer_id = orders.upsert_customer(conn, user)
            oid = orders.insert_pending(conn, customer_id, user['user_id'], idempotency_key, snapshot['total_cents'],
                                        snapshot['currency'], snapshot['discount_cents'], snapshot['shipping_cents'])
            for line in snapshot['items']:
                orders.insert_item(conn, oid, line)
            if snapshot['promo']:
                promos.redeem(conn, snapshot['promo']['code_id'], oid, customer_id, snapshot['discount_cents'])
            checkout.insert(conn, user['user_id'], idempotency_key, request_hash, oid)
            plan = checkout.test_plan(conn, user['user_id'], idempotency_key)
            from opentelemetry.propagate import inject
            carrier = {}
            inject(carrier)
            sagas.insert(conn, oid, correlation(), plan['simulation'] if plan else 'success', plan['fault'] if plan else None,
                         plan['reservation_ttl'] if plan else 900, carrier.get('traceparent'))
    return oid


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
