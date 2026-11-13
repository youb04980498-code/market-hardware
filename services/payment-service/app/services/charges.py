"""Simulated captures. One payment identity per checkout; a provider timeout is reconciled with the same identity."""
from market_common.common import require_staff

from ..clients import orders
from ..core.config import decline_above_cents, testing_enabled
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import payments
from ..schemas.payment import public_payment


def by_order(order_id):
    with transaction() as conn:
        return payments.by_order(conn, order_id)


def exceeds_card_limit(amount_cents):
    """Simulated issuer rule: decline amounts above the configured limit.

    The limit is server configuration, never a customer-controlled input, so it does not weaken the
    rule that public callers cannot choose simulation outcomes. The Saga then compensates normally.
    """
    limit = decline_above_cents()
    return limit > 0 and amount_cents > limit


def charge(body):
    context = orders.order_context(body.order_id)
    if body.amount_cents is not None and body.amount_cents != context['total_cents']:
        fail(409, 'AMOUNT_MISMATCH', 'Payment amount must match the server-calculated order total')
    if body.simulation != 'success' and not testing_enabled():
        fail(403, 'TESTING_DISABLED', 'Payment simulation controls are disabled')
    timeout = False
    key = f'checkout:{body.order_id}'
    with transaction(key) as conn:
        payments.order_lock(conn, body.order_id)
        payment = payments.lock_by_order(conn, body.order_id)
        if payment is None:
            if context['status'] != 'STOCK_RESERVED' or context['saga']['step'] != 'PAY':
                fail(409, 'ORDER_NOT_PAYABLE', 'Checkout is not ready for payment')
            payment = payments.insert_pending(conn, body.order_id, context['total_cents'], context['currency'],
                                              context['auth_user_id'], body.simulation, key)
        if payment['amount_cents'] != context['total_cents'] or payment['currency'] != context['currency']:
            fail(409, 'AMOUNT_MISMATCH', 'Stored payment does not match the order')
        if payment['status'] != 'PENDING':
            return public_payment(payment)
        attempt = payment['attempts'] + 1
        scenario = payment['simulation']
        timeout = attempt == 1 and scenario in ('timeout_once', 'timeout_succeeded')
        status = 'FAILED' if scenario == 'decline' or exceeds_card_limit(payment['amount_cents']) \
            else 'PENDING' if scenario == 'timeout_once' and attempt == 1 else 'SUCCEEDED'
        payment = payments.record_attempt(conn, payment['payment_id'], status, attempt)
        payments.insert_attempt(conn, payment['payment_id'], attempt,
            'TIMEOUT_AFTER_CAPTURE' if scenario == 'timeout_succeeded' and timeout else 'TIMEOUT' if timeout else status)
        if status == 'SUCCEEDED':
            payments.audit_capture(conn, payment['payment_id'], payment['amount_cents'], key)
    if timeout:
        fail(504, 'PROVIDER_TIMEOUT', 'Provider result is uncertain; reconcile using the same payment identity')
    return public_payment(payment)


def customer_payment(order_id, amount_cents, bearer):
    """Public retries always re-enter the durable checkout; they cannot bypass reservations."""
    context = orders.customer_order(order_id, bearer)
    if amount_cents is not None and amount_cents != context['total_cents']:
        fail(409, 'AMOUNT_MISMATCH', 'Payment amount must match the order total')
    orders.resume_checkout(order_id)
    return by_order(order_id)


def visible(payment_id, user):
    with transaction() as conn:
        row = payments.by_id(conn, payment_id)
    if row is None:
        fail(404, 'PAYMENT_NOT_FOUND', 'Payment not found')
    if row['owner_user_id'] != user['user_id']:
        require_staff(user)
    return public_payment(row)
