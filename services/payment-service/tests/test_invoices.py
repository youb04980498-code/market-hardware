"""Step 20: invoice PDF content, amount checks, visibility rules and worker retry logic (no infrastructure)."""
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from payment_service.clients.invoice_store import StoreUnavailable
from payment_service.services import invoice_pdf, invoicing

INVOICE = {'invoice_id': 7, 'invoice_number': 'FA-2026-000007', 'payment_id': 31, 'order_id': 501,
           'issued_at': datetime(2026, 11, 27, 10, 30, tzinfo=UTC), 'total_cents': 24_670,
           'pdf_object_key': 'invoices/2026/FA-2026-000007.pdf', 'status': 'PENDING', 'render_attempts': 1}
ORDER = {'order_id': 501, 'customer_id': 42, 'total_cents': 24_670, 'discount_cents': 2_000, 'shipping_cents': 590,
         'promo': {'code': 'TEST10'},
         'items': [{'product_id': 1, 'sku': 'CPU-R5-7600', 'product_name': 'AMD Ryzen 5 7600', 'quantity': 2,
                    'unit_price_cents': 10_990},
                   {'product_id': 2, 'sku': None, 'product_name': None, 'quantity': 1, 'unit_price_cents': 4_100}]}


def test_amounts_add_up_lines_discount_and_shipping():
    totals = invoice_pdf.amounts(INVOICE, ORDER)
    assert totals['subtotal'] == 2 * 10_990 + 4_100
    assert totals['total'] == totals['subtotal'] - 2_000 + 590 == 24_670
    assert totals['vat'] == 24_670 - round(24_670 / 1.2)


@pytest.mark.parametrize('change', [{'total_cents': 24_671}, {'shipping_cents': 0}, {'discount_cents': 0}])
def test_mismatching_totals_are_never_issued(change):
    with pytest.raises(invoice_pdf.InvoiceMismatch):
        invoice_pdf.amounts(INVOICE, {**ORDER, **change})


def test_invoice_amount_must_equal_the_payment():
    with pytest.raises(invoice_pdf.InvoiceMismatch):
        invoice_pdf.amounts({**INVOICE, 'total_cents': 24_000}, ORDER)


def test_money_is_french_formatted():
    assert invoice_pdf.money(123_456) == '1 234,56 €'
    assert invoice_pdf.money(-2_000) == '-20,00 €'
    assert invoice_pdf.money(5) == '0,05 €'


def test_pdf_is_deterministic_and_carries_the_invoice_identity():
    first, second = invoice_pdf.render(INVOICE, ORDER), invoice_pdf.render(INVOICE, ORDER)
    assert first.startswith(b'%PDF-') and first == second
    for text in (b'FA-2026-000007', b'CPU-R5-7600', b'Produit 2', b'TEST10', b'27/11/2026'):
        assert text in first


def test_long_orders_continue_on_a_second_page():
    many = {**ORDER, 'discount_cents': 0, 'shipping_cents': 0, 'total_cents': 60 * 100,
            'items': [{'product_id': i, 'sku': f'SKU-{i}', 'product_name': f'Article {i}', 'quantity': 1,
                       'unit_price_cents': 100} for i in range(1, 61)]}
    data = invoice_pdf.render({**INVOICE, 'total_cents': 6_000}, many)
    assert data.count(b'/Type /Page\n') + data.count(b'/Type /Page ') >= 2 or b'/Count 2' in data or b'/Count 3' in data


def test_only_payment_succeeded_events_create_invoices():
    assert invoicing.record_payment({'event_type': 'payment.failed', 'payload': {'payment_id': 1}}) is None


def row(owner=42, status='ISSUED'):
    return {**INVOICE, 'status': status, 'owner_user_id': owner}


def test_customer_sees_own_invoice_but_not_another_one():
    assert invoicing._visible(row(), {'user_id': 42, 'roles': ['customer']})
    with pytest.raises(HTTPException) as other:
        invoicing._visible(row(), {'user_id': 43, 'roles': ['customer']})
    assert other.value.status_code == 404 and other.value.detail['code'] == 'INVOICE_NOT_FOUND'
    assert invoicing._visible(row(), {'user_id': 1, 'roles': ['staff']})


def test_download_path_only_when_issued():
    assert invoicing.public_invoice(row())['download_path'] == '/api/payments/invoices/7/pdf'
    assert invoicing.public_invoice(row(status='PENDING'))['download_path'] is None


@pytest.mark.parametrize(('attempts', 'seconds'), [(0, 1), (1, 2), (5, 32), (8, 256), (20, 256)])
def test_retry_delay_grows_and_is_bounded(attempts, seconds):
    assert invoicing.delay(attempts) == seconds <= invoicing.MAX_DELAY_SECONDS


class FakeTransaction:
    def __init__(self, calls):
        self.calls = calls

    def __call__(self, key=None):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_render_failure_keeps_invoice_pending_and_postpones(monkeypatch):
    calls = []
    monkeypatch.setattr(invoicing, 'transaction', FakeTransaction(calls))
    monkeypatch.setattr(invoicing.invoices, 'claim_due', lambda conn, limit: [INVOICE])
    monkeypatch.setattr(invoicing.invoices, 'issue', lambda conn, invoice_id, cause=None: calls.append(('issue', invoice_id)))
    monkeypatch.setattr(invoicing.invoices, 'postpone',
                        lambda conn, invoice_id, code, wait: calls.append(('postpone', invoice_id, code, wait)))
    monkeypatch.setattr(invoicing.orders, 'order_context', lambda order_id: ORDER)

    class DownStore:
        def put(self, key, data):
            raise StoreUnavailable('ConnectionRefused')

    assert invoicing.render_due(DownStore()) == 0
    assert calls == [('postpone', 7, 'ConnectionRefused', 2)]


def test_render_success_uploads_then_issues(monkeypatch):
    calls, stored = [], {}
    monkeypatch.setattr(invoicing, 'transaction', FakeTransaction(calls))
    monkeypatch.setattr(invoicing.invoices, 'claim_due', lambda conn, limit: [INVOICE])
    monkeypatch.setattr(invoicing.invoices, 'issue', lambda conn, invoice_id, cause=None: calls.append(('issue', invoice_id)) or {})
    monkeypatch.setattr(invoicing.orders, 'order_context', lambda order_id: ORDER)

    class Store:
        def put(self, key, data):
            stored[key] = data
            calls.append(('put', key))

    assert invoicing.render_due(Store()) == 1
    assert calls == [('put', INVOICE['pdf_object_key']), ('issue', 7)]
    assert stored[INVOICE['pdf_object_key']].startswith(b'%PDF-')


def test_mismatch_is_postponed_with_the_longest_delay(monkeypatch):
    calls = []
    monkeypatch.setattr(invoicing, 'transaction', FakeTransaction(calls))
    monkeypatch.setattr(invoicing.invoices, 'claim_due', lambda conn, limit: [INVOICE])
    monkeypatch.setattr(invoicing.invoices, 'postpone',
                        lambda conn, invoice_id, code, wait: calls.append((code, wait)))
    monkeypatch.setattr(invoicing.orders, 'order_context', lambda order_id: {**ORDER, 'total_cents': 1})
    class Store:
        def put(self, key, data):
            raise AssertionError('a mismatching invoice must never be stored')

    assert invoicing.render_due(Store()) == 0
    assert calls == [('INVOICE_TOTAL_MISMATCH', invoicing.MAX_DELAY_SECONDS)]


def test_document_requires_an_issued_invoice_with_a_stored_pdf(monkeypatch):
    monkeypatch.setattr(invoicing, 'transaction', FakeTransaction([]))
    owner = {'user_id': 42, 'roles': ['customer']}

    def lookup(status):
        monkeypatch.setattr(invoicing.invoices, 'by_id', lambda conn, invoice_id: row(status=status))

    lookup('PENDING')
    with pytest.raises(HTTPException) as pending:
        invoicing.document(7, owner, lambda: None)
    assert pending.value.detail['code'] == 'INVOICE_NOT_READY'

    lookup('ISSUED')

    class Empty:
        def get(self, key):
            return None

    with pytest.raises(HTTPException) as missing:
        invoicing.document(7, owner, Empty)
    assert missing.value.detail['code'] == 'INVOICE_DOCUMENT_MISSING'

    class Down:
        def get(self, key):
            raise StoreUnavailable('down')

    with pytest.raises(HTTPException) as down:
        invoicing.document(7, owner, Down)
    assert down.value.status_code == 503

    class Full:
        def get(self, key):
            return b'%PDF-1.4'

    assert invoicing.document(7, owner, Full)[1] == b'%PDF-1.4'


def test_rendering_continues_the_checkout_correlation_and_names_its_cause(monkeypatch):
    seen = {}
    monkeypatch.setattr(invoicing, 'transaction', FakeTransaction([]))
    cause = '11111111-2222-3333-4444-555555555555'
    monkeypatch.setattr(invoicing.invoices, 'claim_due', lambda conn, limit: [
        {**INVOICE, 'correlation_id': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', 'cause_event_id': cause}])

    def order_context(order_id):
        seen['correlation'] = invoicing.CORRELATION.get()
        return ORDER

    monkeypatch.setattr(invoicing.orders, 'order_context', order_context)
    monkeypatch.setattr(invoicing.invoices, 'issue', lambda conn, invoice_id, cause_event_id=None:
                        seen.update(issued=invoice_id, cause=cause_event_id) or {})

    class Store:
        def put(self, key, data):
            pass

    assert invoicing.render_due(Store()) == 1
    assert seen == {'correlation': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', 'issued': 7, 'cause': cause}
    assert invoicing.CORRELATION.get() is None  # restored after the invoice
