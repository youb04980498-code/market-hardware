"""Order confirmation e-mails (step 21, ADR 0027).

1. record_invoice_ready(): an invoice.ready event creates at most one PENDING delivery per invoice. The address
   is asked to Orders (internal API) and never travels in Kafka. Only an ISSUED invoice is notified, so no e-mail
   can exist before the payment is confirmed (BR-11).
2. send_due(): each PENDING delivery is sent by SMTP with its invoice PDF, then marked SENT. SMTP, Orders or MinIO
   unavailable: attempts + 1, last_error and a growing delay; after MAX_ATTEMPTS the delivery becomes FAILED.
"""
import logging

from market_common.common import RemoteError

from ..clients import orders
from ..clients.invoice_store import StoreUnavailable
from ..clients.mailer import MailUnavailable
from ..core.config import mail_settings
from ..core.database import transaction
from ..repositories import invoices, notifications
from . import invoice_email

LOG = logging.getLogger('notifications')
MAX_ATTEMPTS = 10
MAX_DELAY_SECONDS = 300


class MissingDocument(RuntimeError):
    pass


def record_invoice_ready(document, contact_of=None):
    """Returns the invoice's delivery (new or existing), or None when the event does not call for one."""
    if document.get('event_type') != 'invoice.ready':
        return None
    invoice_id = int(document['payload']['invoice_id'])
    with transaction() as conn:
        existing = notifications.by_invoice(conn, invoice_id)
    if existing is not None:
        with transaction() as conn:
            invoices.remember(conn, document['event_id'], document['event_type'], notifications.CONSUMER)
        return existing
    contact = (contact_of or orders.order_contact)(int(document['payload']['order_id']))
    with transaction(key=f'notification:{invoice_id}') as conn:
        invoices.remember(conn, document['event_id'], document['event_type'], notifications.CONSUMER)
        notifications.lock_invoice(conn, invoice_id)
        existing = notifications.by_invoice(conn, invoice_id)
        if existing is not None:
            return existing
        invoice = notifications.issued_invoice(conn, invoice_id)
        if invoice is None:
            return None
        return notifications.create(conn, invoice_id, contact['email'], invoice_email.message_id(invoice))


def delay(attempts):
    return min(MAX_DELAY_SECONDS, 2 ** min(attempts, 8))


def send_due(store, mailer, limit=10, settings=None):
    """Sends the due PENDING deliveries; returns how many were sent."""
    settings = settings or mail_settings()
    with transaction() as conn:
        due = notifications.claim_due(conn, limit)
    count = 0
    for delivery in due:
        try:
            order = orders.order_context(delivery['order_id'])
            contact = {**orders.order_contact(delivery['order_id']), 'email': delivery['recipient']}
            pdf = store.get(delivery['pdf_object_key'])
            if pdf is None:
                raise MissingDocument('INVOICE_DOCUMENT_MISSING')
            mailer.send(invoice_email.build(delivery, order, contact, pdf, settings))
            with transaction() as conn:
                count += notifications.sent(conn, delivery['delivery_id']) is not None
        except (RemoteError, StoreUnavailable, MailUnavailable, MissingDocument) as exc:
            code = getattr(exc, 'code', None) or str(exc) or type(exc).__name__
            give_up = delivery['attempts'] + 1 >= MAX_ATTEMPTS
            wait = delay(delivery['attempts'])
            with transaction() as conn:
                notifications.failed_attempt(conn, delivery['delivery_id'], code, wait, give_up)
            LOG.warning('Notification for %s %s: %s', delivery['invoice_number'],
                        'FAILED' if give_up else f'retry in {wait}s', code)
    return count


def heartbeat(state):
    with transaction() as conn:
        conn.execute('''INSERT INTO monitoring.worker_status(worker_name,state) VALUES('notification',%s)
            ON CONFLICT(worker_name) DO UPDATE SET checked_at=now(),state=excluded.state''', (state,))
