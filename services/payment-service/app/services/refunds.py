"""Idempotent refunds with a durable Orders notification that is reconciled if Orders is unavailable."""
from market_common.common import event, fingerprint

from ..clients import orders
from ..core.database import transaction
from ..exceptions.errors import RemoteError, fail, payment_not_found
from ..repositories import payments, refunds
from ..schemas.payment import REFUND_FIELDS


def notify(payment_id):
    with transaction() as conn:
        payment = payments.by_id(conn, payment_id)
    orders.refund_status_changed(payment['order_id'])
    with transaction() as conn:
        refunds.clear_notification(conn, payment_id)


def refund_payment(payment_id, amount, key, saga_compensation=False):
    with transaction() as conn:
        context_payment = payments.by_id(conn, payment_id)
    if context_payment is None:
        payment_not_found()
    context = orders.order_context(context_payment['order_id'])
    if context['auth_user_id'] != context_payment['owner_user_id']:
        fail(409, 'ORDER_MISMATCH', 'Payment ownership does not match the order')
    if not saga_compensation and not context['complete']:
        fail(409, 'CHECKOUT_IN_PROGRESS', 'A checkout in progress owns its financial compensation')
    request_hash = fingerprint({'payment_id': payment_id, 'amount_cents': amount})
    failed = False
    with transaction(key) as conn:
        payment = payments.lock(conn, payment_id)
        existing = refunds.lock_by_key(conn, payment_id, key)
        if existing and existing['request_hash'] != request_hash:
            fail(409, 'IDEMPOTENCY_CONFLICT', 'Refund key identifies a different request')
        if existing and existing['status'] == 'SUCCEEDED':
            result = existing
        else:
            if payment['status'] != 'SUCCEEDED':
                fail(409, 'NOT_REFUNDABLE', 'Payment is not refundable')
            if existing:
                result = refunds.retry(conn, existing['refund_id'])
            else:
                result = refunds.insert_pending(conn, payment_id, key, amount, request_hash)
            failed = payment['simulation'] == 'refund_fail_once' and result['attempts'] == 1
            result = refunds.settle(conn, result['refund_id'], failed)
            if not failed:
                payments.audit_refund(conn, payment_id, amount, str(result['refund_id']))
                if refunds.refunded_total(conn, payment_id) == payment['amount_cents']:
                    payments.mark_refunded(conn, payment_id)
                event(conn, 'payments', 'payment.refund_succeeded', 'payment', payment_id,
                    {'payment_id': payment_id, 'order_id': payment['order_id'], 'refund_id': result['refund_id'], 'amount_cents': amount}, key)
            else:
                event(conn, 'payments', 'payment.refund_failed', 'payment', payment_id,
                    {'payment_id': payment_id, 'refund_id': result['refund_id']}, key)
    if failed:
        fail(503, 'REFUND_PROVIDER_UNAVAILABLE', 'Refund failed; retry the same idempotent request')
    try:
        notify(payment_id)
    except RemoteError:
        pass  # notify_pending is durable and reconciled by the maintenance cycle.
    return {k: result[k] for k in REFUND_FIELDS}


def reconcile():
    with transaction() as conn:
        rows = refunds.pending_notifications(conn)
    count = 0
    for row in rows:
        notify(row['payment_id'])
        count += 1
    return {'reconciled': count}
