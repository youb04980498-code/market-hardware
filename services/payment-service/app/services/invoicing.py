"""Automatic invoices (step 20, ADR 0026).

1. record_payment(): a payment.succeeded event creates at most one PENDING invoice per payment. The event is
   remembered in the inbox (event_id) and the invoice is unique per payment_id, so a replayed or duplicated event
   never creates a second invoice.
2. render_due(): each PENDING invoice is rendered from the order frozen by Orders (internal API, never its
   tables), stored in MinIO, then marked ISSUED; the database writes invoice.ready to the Payments outbox in the
   same transaction. Orders or MinIO unavailable: the invoice stays PENDING and is retried with a growing delay.
3. for_order() / document(): what the customer (owner of the payment) or the staff may read.
"""
import logging

from market_common.common import CORRELATION, RemoteError, fail, roles

from ..clients import orders
from ..clients.invoice_store import StoreUnavailable
from ..core.database import transaction
from ..repositories import invoices, payments

LOG = logging.getLogger('invoices')
ELIGIBLE = ('SUCCEEDED', 'REFUNDED')
MAX_DELAY_SECONDS = 300


def record_payment(document):
    """Returns the payment's invoice (new or existing), or None when the event does not call for one."""
    if document.get('event_type') != 'payment.succeeded':
        return None
    payment_id = int(document['payload']['payment_id'])
    with transaction(key=f'invoice:{payment_id}') as conn:
        invoices.remember(conn, document['event_id'], document['event_type'])
        invoices.lock_payment(conn, payment_id)
        existing = invoices.by_payment(conn, payment_id)
        if existing is not None:
            return existing
        payment = payments.by_id(conn, payment_id)
        # Live checkouts only: historical/seed payments carry no owner and keep their seeded invoices.
        if payment is None or payment['status'] not in ELIGIBLE or payment['owner_user_id'] is None:
            return None
        return invoices.create_pending(conn, payment)


def delay(attempts):
    return min(MAX_DELAY_SECONDS, 2 ** min(attempts, 8))


def render_due(store, limit=10, render=None):
    """Renders the due PENDING invoices; returns how many were issued."""
    if render is None:
        from .invoice_pdf import render
    from .invoice_pdf import InvoiceMismatch
    with transaction() as conn:
        due = invoices.claim_due(conn, limit)
    issued = 0
    for invoice in due:
        # Continue the checkout's correlation: the Orders call and invoice.ready carry the payment's identifier.
        token = CORRELATION.set(str(invoice['correlation_id'])) if invoice.get('correlation_id') else None
        try:
            order = orders.order_context(invoice['order_id'])
            store.put(invoice['pdf_object_key'], render(invoice, order))
            with transaction(key=f'invoice:{invoice["payment_id"]}') as conn:
                issued += invoices.issue(conn, invoice['invoice_id'], invoice.get('cause_event_id')) is not None
        except (RemoteError, StoreUnavailable, InvoiceMismatch) as exc:
            code = getattr(exc, 'code', None) or str(exc) or type(exc).__name__
            # A total that does not add up will not fix itself: retry rarely and keep it visible for the staff.
            wait = MAX_DELAY_SECONDS if isinstance(exc, InvoiceMismatch) else delay(invoice['render_attempts'])
            with transaction() as conn:
                invoices.postpone(conn, invoice['invoice_id'], code, wait)
            LOG.warning('Invoice %s pending: %s (retry in %ss)', invoice['invoice_number'], code, wait)
        finally:
            if token is not None:
                CORRELATION.reset(token)
    return issued


def heartbeat(state):
    with transaction() as conn:
        invoices.heartbeat(conn, state)


def _visible(row, user):
    if row is None:
        fail(404, 'INVOICE_NOT_FOUND', 'Invoice not found')
    # Another customer's invoice is reported as absent, like another customer's order.
    if row['owner_user_id'] != user['user_id'] and not roles(user) & {'staff', 'admin'}:
        fail(404, 'INVOICE_NOT_FOUND', 'Invoice not found')
    return row


def public_invoice(row):
    ready = row['status'] == 'ISSUED'
    return {'invoice_id': row['invoice_id'], 'invoice_number': row['invoice_number'], 'order_id': row['order_id'],
            'payment_id': row['payment_id'], 'status': row['status'], 'issued_at': row['issued_at'],
            'total_cents': row['total_cents'], 'emailed_at': row.get('emailed_at'),
            'download_path': f'/api/payments/invoices/{row["invoice_id"]}/pdf' if ready else None}


def for_order(order_id, user):
    with transaction() as conn:
        return public_invoice(_visible(invoices.latest_for_order(conn, order_id), user))


def document(invoice_id, user, store_factory=None):
    with transaction() as conn:
        row = _visible(invoices.by_id(conn, invoice_id), user)
    if row['status'] != 'ISSUED':
        fail(409, 'INVOICE_NOT_READY', 'The invoice is being generated')
    try:
        if store_factory is None:
            from ..clients.invoice_store import InvoiceStore
            store_factory = InvoiceStore.from_env
        data = store_factory().get(row['pdf_object_key'])
    except StoreUnavailable:
        fail(503, 'INVOICE_STORE_UNAVAILABLE', 'Invoice storage temporarily unavailable')
    if data is None:
        # Invoices of the historical volume dataset were seeded without a document.
        fail(404, 'INVOICE_DOCUMENT_MISSING', 'No document is stored for this invoice')
    return row, data
