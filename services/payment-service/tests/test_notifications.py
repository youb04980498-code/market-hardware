"""Step 21: confirmation e-mail content, retries and give-up rules (no infrastructure)."""
from datetime import UTC, datetime

from payment_service.clients.mailer import Mailer, MailUnavailable
from payment_service.services import invoice_email, notifications

SETTINGS = {'sender': 'Market Hardware <commandes@market-hardware.example>', 'shop_url': 'http://localhost:8080/'}
INVOICE = {'invoice_id': 7, 'invoice_number': 'FA-2026-000007', 'order_id': 501, 'payment_id': 31,
           'total_cents': 24_670, 'issued_at': datetime(2026, 11, 27, 10, 30, tzinfo=UTC)}
ORDER = {'order_id': 501, 'total_cents': 24_670, 'discount_cents': 2_000, 'shipping_cents': 590,
         'items': [{'product_id': 1, 'sku': 'CPU', 'product_name': 'Ryzen <5> & co', 'quantity': 2,
                    'unit_price_cents': 10_990},
                   {'product_id': 2, 'sku': None, 'product_name': None, 'quantity': 1, 'unit_price_cents': 4_100}]}
CONTACT = {'first_name': 'Léa', 'last_name': 'Martin', 'email': 'lea@example.test'}
PDF = b'%PDF-1.4 test'


def test_email_carries_the_invoice_and_a_stable_identity():
    message = invoice_email.build(INVOICE, ORDER, CONTACT, PDF, SETTINGS)
    again = invoice_email.build(INVOICE, ORDER, CONTACT, PDF, SETTINGS)
    assert message['Message-ID'] == again['Message-ID'] == '<invoice-7.FA-2026-000007@market-hardware.example>'
    assert message['To'] == 'Léa Martin <lea@example.test>' or 'lea@example.test' in message['To']
    assert 'FA-2026-000007' in message['Subject'] and '501' in message['Subject']
    attachments = list(message.iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_filename() == 'FA-2026-000007.pdf'
    assert attachments[0].get_content_type() == 'application/pdf' and attachments[0].get_content() == PDF


def test_email_body_lists_lines_discount_shipping_total_and_link():
    message = invoice_email.build(INVOICE, ORDER, CONTACT, PDF, SETTINGS)
    text = message.get_body(('plain',)).get_content()
    assert 'Bonjour Léa,' in text
    assert 'Produit 2 × 1' in text and 'Remise : -20,00 €' in text and 'Frais de port : 5,90 €' in text
    assert 'Total payé : 246,70 €' in text
    assert 'http://localhost:8080/account/orders/501' in text


def test_html_part_escapes_product_names():
    html = invoice_email.build(INVOICE, ORDER, CONTACT, PDF, SETTINGS).get_body(('html',)).get_content()
    assert 'Ryzen &lt;5&gt; &amp; co' in html and '<5>' not in html


def test_email_without_a_name_still_has_a_recipient():
    message = invoice_email.build(INVOICE, ORDER, {'email': 'x@example.test'}, PDF, SETTINGS)
    assert 'x@example.test' in message['To']
    assert message.get_body(('plain',)).get_content().startswith('Bonjour,')


def test_only_invoice_ready_events_create_deliveries():
    assert notifications.record_invoice_ready({'event_type': 'payment.succeeded', 'payload': {}}) is None


def test_unreachable_smtp_server_is_a_retryable_error():
    mailer = Mailer({'host': '127.0.0.1', 'port': 9, 'timeout': 2})
    try:
        mailer.send(invoice_email.build(INVOICE, ORDER, CONTACT, PDF, SETTINGS))
    except MailUnavailable:
        return
    raise AssertionError('expected MailUnavailable')


class FakeTransaction:
    def __call__(self, key=None):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def delivery(attempts=0):
    return {**INVOICE, 'delivery_id': 3, 'recipient': 'lea@example.test', 'attempts': attempts,
            'pdf_object_key': 'invoices/2026/FA-2026-000007.pdf'}


def wire(monkeypatch, rows, pdf=PDF):
    calls = []
    monkeypatch.setattr(notifications, 'transaction', FakeTransaction())
    monkeypatch.setattr(notifications.notifications, 'claim_due', lambda conn, limit: rows)
    monkeypatch.setattr(notifications.notifications, 'sent', lambda conn, delivery_id: calls.append(('sent',)) or {})
    monkeypatch.setattr(notifications.notifications, 'failed_attempt',
                        lambda conn, delivery_id, code, wait, give_up: calls.append((code, wait, give_up)))
    monkeypatch.setattr(notifications.orders, 'order_context', lambda order_id: ORDER)
    monkeypatch.setattr(notifications.orders, 'order_contact', lambda order_id: dict(CONTACT))

    class Store:
        def get(self, key):
            return pdf

    return calls, Store()


class Outbox:
    def __init__(self, fail=False):
        self.fail, self.messages = fail, []

    def send(self, message):
        if self.fail:
            raise MailUnavailable('ConnectionRefusedError')
        self.messages.append(message)


def test_sent_delivery_is_marked_sent(monkeypatch):
    calls, store = wire(monkeypatch, [delivery()])
    mailer = Outbox()
    assert notifications.send_due(store, mailer, settings=SETTINGS) == 1
    assert calls == [('sent',)] and len(mailer.messages) == 1
    assert mailer.messages[0]['To'].endswith('<lea@example.test>')


def test_smtp_outage_is_retried_with_a_growing_delay(monkeypatch):
    calls, store = wire(monkeypatch, [delivery(attempts=3)])
    assert notifications.send_due(store, Outbox(fail=True), settings=SETTINGS) == 0
    assert calls == [('ConnectionRefusedError', 8, False)]


def test_delivery_gives_up_after_the_last_attempt(monkeypatch):
    calls, store = wire(monkeypatch, [delivery(attempts=notifications.MAX_ATTEMPTS - 1)])
    notifications.send_due(store, Outbox(fail=True), settings=SETTINGS)
    assert calls[0][2] is True


def test_missing_pdf_is_never_sent_without_its_invoice(monkeypatch):
    calls, store = wire(monkeypatch, [delivery()], pdf=None)
    mailer = Outbox()
    assert notifications.send_due(store, mailer, settings=SETTINGS) == 0
    assert mailer.messages == [] and calls[0][0] == 'INVOICE_DOCUMENT_MISSING'
