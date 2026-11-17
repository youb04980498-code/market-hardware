"""Product returns (step 9, ADR 0018): request by the customer, decision, reception and refund by the staff.

The stock service owns the returns (they come back from its parcels into its stock). Ownership, paid prices and
the order total come from the Orders API; the refund goes through the payment service's internal API with the
idempotency key `return:<id>`, so a retried refund never pays twice. A partial return refunds the returned lines
at the price paid, net of the order-level promotion discount in proportion; when the whole payment has been
refunded, the payment service marks it REFUNDED and Orders follows (existing reconciliation).
"""
import psycopg

from market_common.common import RemoteError, require_staff, roles

from ..clients import orders, payments
from ..core import cache
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import returns as repo

PUBLIC = ['return_id', 'order_id', 'shipment_id', 'warehouse_id', 'warehouse_name', 'status', 'reason', 'rejection_reason',
          'requested_at', 'decided_at', 'received_at', 'refunded_at', 'refund_cents', 'shipping_refund_cents', 'refund_error',
          'delivered_at']
CODES = [('does not belong', 'PRODUCT_NOT_IN_ORDER'), ('Only a delivered parcel', 'NOT_DELIVERED'),
         ('Return window closed', 'RETURN_WINDOW_CLOSED'), ('exceeds the delivered quantity', 'RETURN_QUANTITY_EXCEEDED'),
         ('Invalid return transition', 'INVALID_RETURN_TRANSITION'), ('needs a disposition', 'DISPOSITION_REQUIRED'),
         ('is final', 'RETURN_FINAL'), ('empty return', 'EMPTY_RETURN'), ('capacity', 'WAREHOUSE_FULL')]


def refused(exc):
    message = (exc.diag.message_primary or '') if exc.diag else ''
    for fragment, code in CODES:
        if fragment in message:
            fail(409, code, message)
    fail(409, 'RETURN_RULE_VIOLATION', message or 'Return rule violated')


def view(conn, row):
    return {**{k: row[k] for k in PUBLIC}, 'items': repo.lines(conn, row['return_id'])}


def owned_order(order_id, user):
    context = orders.order_context(order_id)
    if context['auth_user_id'] != user['user_id'] and not roles(user) & {'staff', 'admin'}:
        fail(404, 'NOT_FOUND', 'Order not found')
    return context


def create(body, user):
    context = owned_order(body.order_id, user)
    paid = {i['product_id']: i['unit_price_cents'] for i in context['items']}
    try:
        with transaction(f'order:{body.order_id}:return') as conn:
            parcels = repo.parcels_of(conn, body.order_id)
            groups: dict[int, list] = {}
            for line in body.items:
                if line.product_id not in parcels or line.product_id not in paid:
                    fail(422, 'PRODUCT_NOT_IN_ORDER', f'Product {line.product_id} was not shipped in this order')
                groups.setdefault(parcels[line.product_id][0], []).append(line)
            created = []
            for shipment_id, lines in groups.items():
                rid = repo.insert(conn, shipment_id, body.order_id, user['user_id'], body.reason)
                for line in lines:
                    repo.add_line(conn, rid, line.product_id, line.quantity, paid[line.product_id])
                created.append(view(conn, repo.by_id(conn, rid)))
    except psycopg.errors.CheckViolation as exc:
        refused(exc)
    return {'returns': created}


def for_order(order_id, user):
    owned_order(order_id, user)
    with transaction() as conn:
        return {'order_id': order_id, 'returns': [view(conn, r) for r in repo.for_order(conn, order_id)]}


def listing(status, limit):
    with transaction() as conn:
        return {'items': [view(conn, r) for r in repo.page(conn, status, limit)], 'open_counts': repo.open_counts(conn)}


def _locked(conn, return_id):
    row = repo.lock(conn, return_id)
    if row is None:
        fail(404, 'NOT_FOUND', 'Return not found')
    return row


def decide(return_id, body, user):
    require_staff(user)
    if not body.approve and not body.rejection_reason:
        fail(422, 'REJECTION_REASON_REQUIRED', 'A rejected return needs its reason')
    try:
        with transaction(f'return:{return_id}:decision') as conn:
            _locked(conn, return_id)
            if body.approve:
                repo.set_status(conn, return_id, 'APPROVED')
            else:
                repo.set_status(conn, return_id, 'REJECTED', rejection_reason=body.rejection_reason)
            return view(conn, repo.by_id(conn, return_id))
    except psycopg.errors.CheckViolation as exc:
        refused(exc)


def receive(return_id, body, user):
    """Each line restocked or scrapped; restocked units are back in stock in the same transaction."""
    require_staff(user)
    pairs = []
    try:
        with transaction(f'return:{return_id}:reception') as conn:
            row = _locked(conn, return_id)
            for line in body.lines:
                if repo.set_disposition(conn, return_id, line.product_id, line.disposition) == 0:
                    fail(422, 'PRODUCT_NOT_IN_RETURN', f'Product {line.product_id} is not part of this return')
                if line.disposition == 'RESTOCK':
                    pairs.append((line.product_id, row['warehouse_id']))
            repo.set_status(conn, return_id, 'RECEIVED')
            cache.publish(conn, pairs)
            return view(conn, repo.by_id(conn, return_id))
    except psycopg.errors.CheckViolation as exc:
        cache.forget(pairs)
        refused(exc)


def refund_amount(lines, context) -> int:
    """Returned lines at the price paid, net of the order-level discount in proportion (shipping excluded)."""
    value = sum(line['quantity'] * line['unit_price_cents'] for line in lines)
    subtotal = sum(i['quantity'] * i['unit_price_cents'] for i in context['items'])
    if not subtotal:
        return 0
    paid_for_lines = context['total_cents'] - context.get('shipping_cents', 0)
    return min(value, round(value * paid_for_lines / subtotal))


def shipping_refund(context, completes_order) -> int:
    """Step 5b: the shipping fee comes back with the return that completes the return of the whole order."""
    return context.get('shipping_cents', 0) if completes_order else 0


def refund(return_id, user):
    require_staff(user)
    with transaction() as conn:
        row = repo.by_id(conn, return_id)
        if row is None:
            fail(404, 'NOT_FOUND', 'Return not found')
        if row['status'] != 'RECEIVED':
            fail(409, 'INVALID_RETURN_TRANSITION', 'Only a received return can be refunded')
        lines = repo.lines(conn, return_id)
        completes = repo.completes_order(conn, row['order_id'], return_id)
    context = orders.order_context(row['order_id'])
    shipping_back = shipping_refund(context, completes)
    amount = refund_amount(lines, context) + shipping_back
    try:
        payment = payments.for_order(row['order_id'])
        if payment is None:
            fail(409, 'PAYMENT_NOT_FOUND', 'No payment to refund for this order')
        result = payments.refund(payment['payment_id'], amount, f'return:{return_id}')
    except RemoteError as exc:
        with transaction() as conn:
            repo.record_refund_error(conn, return_id, exc.code)
        raise
    try:
        with transaction(f'return:{return_id}:refund') as conn:
            _locked(conn, return_id)
            repo.set_status(conn, return_id, 'REFUNDED', refund_cents=amount, shipping_refund_cents=shipping_back,
                            payment_refund_id=str(result['refund_id']), refund_error=None)
            return view(conn, repo.by_id(conn, return_id))
    except psycopg.errors.CheckViolation as exc:
        refused(exc)
