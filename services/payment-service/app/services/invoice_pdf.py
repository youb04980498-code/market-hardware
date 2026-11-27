"""Invoice PDF rendering with ReportLab (step 20, ADR 0026). Used by the invoice worker only.

The document is built from the invoice row (number, date, total) and the order as frozen by Orders at checkout
(lines, quantities, unit prices, discount, shipping). Rendering is deterministic: the same invoice and order give
the same bytes, so a retried upload rewrites an identical object.
"""
from datetime import UTC
from io import BytesIO

MERCHANT = ('Market Hardware SAS (société fictive de démonstration)', '12 rue de la Démonstration, 75011 Paris',
            'SIREN 000 000 000 (fictif) · TVA FR00 000000000 (fictif)')
VAT_RATE_PERCENT = 20


class InvoiceMismatch(ValueError):
    """The order lines do not add up to the invoiced amount: never issue such a document."""


def money(cents):
    sign = '-' if cents < 0 else ''
    euros, rest = divmod(abs(int(cents)), 100)
    return f'{sign}{euros:,}'.replace(',', ' ') + f',{rest:02d} €'


def lines(order):
    return [{'label': item.get('product_name') or f'Produit {item["product_id"]}', 'sku': item.get('sku') or '',
             'quantity': int(item['quantity']), 'unit_cents': int(item['unit_price_cents']),
             'total_cents': int(item['quantity']) * int(item['unit_price_cents'])} for item in order['items']]


def amounts(invoice, order):
    """Subtotal, discount, shipping, total and included VAT, checked against the invoice and the order."""
    subtotal = sum(line['total_cents'] for line in lines(order))
    discount, shipping = int(order.get('discount_cents') or 0), int(order.get('shipping_cents') or 0)
    total = subtotal - discount + shipping
    if total != int(order['total_cents']) or total != int(invoice['total_cents']):
        raise InvoiceMismatch('INVOICE_TOTAL_MISMATCH')
    vat = total - round(total * 100 / (100 + VAT_RATE_PERCENT))
    return {'subtotal': subtotal, 'discount': discount, 'shipping': shipping, 'total': total, 'vat': vat}


def render(invoice, order):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    totals = amounts(invoice, order)
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1, pageCompression=0)
    pdf.setTitle(f'Facture {invoice["invoice_number"]}')
    pdf.setAuthor(MERCHANT[0])
    width, height = A4
    left, right = 18 * mm, width - 18 * mm
    issued = invoice['issued_at'].astimezone(UTC).strftime('%d/%m/%Y')

    def header():
        pdf.setFont('Helvetica-Bold', 16)
        pdf.drawString(left, height - 25 * mm, 'FACTURE')
        pdf.setFont('Helvetica', 9)
        for index, text in enumerate(MERCHANT):
            pdf.drawString(left, height - (33 + 4.5 * index) * mm, text)
        pdf.setFont('Helvetica-Bold', 10)
        pdf.drawRightString(right, height - 25 * mm, f'N° {invoice["invoice_number"]}')
        pdf.setFont('Helvetica', 9)
        pdf.drawRightString(right, height - 31 * mm, f'Date : {issued}')
        pdf.drawRightString(right, height - 35.5 * mm, f'Commande n° {order["order_id"]}')
        pdf.drawRightString(right, height - 40 * mm, f'Paiement n° {invoice["payment_id"]}')
        pdf.drawRightString(right, height - 44.5 * mm, f'Client n° {order["customer_id"]}')
        top = height - 58 * mm
        pdf.setFont('Helvetica-Bold', 9)
        pdf.drawString(left, top, 'Article')
        pdf.drawRightString(right - 62 * mm, top, 'Qté')
        pdf.drawRightString(right - 32 * mm, top, 'Prix unitaire TTC')
        pdf.drawRightString(right, top, 'Total TTC')
        pdf.line(left, top - 2 * mm, right, top - 2 * mm)
        pdf.setFont('Helvetica', 9)
        return top - 7 * mm

    y = header()
    for line in lines(order):
        label = simpleSplit(line['label'], 'Helvetica', 9, right - left - 80 * mm) or ['']
        needed = (len(label) + (1 if line['sku'] else 0)) * 4.5 * mm + 2 * mm
        if y - needed < 50 * mm:
            pdf.showPage()
            y = header()
        pdf.drawRightString(right - 62 * mm, y, str(line['quantity']))
        pdf.drawRightString(right - 32 * mm, y, money(line['unit_cents']))
        pdf.drawRightString(right, y, money(line['total_cents']))
        for text in label:
            pdf.drawString(left, y, text)
            y -= 4.5 * mm
        if line['sku']:
            pdf.setFont('Helvetica', 7.5)
            pdf.drawString(left, y, f'Réf. {line["sku"]}')
            pdf.setFont('Helvetica', 9)
            y -= 4.5 * mm
        y -= 2 * mm

    pdf.line(left, y + 1 * mm, right, y + 1 * mm)
    y -= 5 * mm
    rows = [('Sous-total articles', totals['subtotal'])]
    if totals['discount']:
        promo = (order.get('promo') or {}).get('code')
        rows.append((f'Remise{" (code " + promo + ")" if promo else ""}', -totals['discount']))
    rows.append(('Frais de port' if totals['shipping'] else 'Frais de port (offerts)', totals['shipping']))
    for label, cents in rows:
        pdf.drawRightString(right - 32 * mm, y, label)
        pdf.drawRightString(right, y, money(cents))
        y -= 5 * mm
    pdf.setFont('Helvetica-Bold', 11)
    pdf.drawRightString(right - 32 * mm, y - 1 * mm, 'Total TTC payé')
    pdf.drawRightString(right, y - 1 * mm, money(totals['total']))
    pdf.setFont('Helvetica', 8.5)
    pdf.drawRightString(right, y - 7 * mm, f'dont TVA {VAT_RATE_PERCENT} % : {money(totals["vat"])}')
    pdf.setFont('Helvetica', 7.5)
    pdf.drawString(left, 20 * mm, 'Paiement par carte simulé (environnement de démonstration). Document généré '
                   'automatiquement après confirmation du paiement.')
    pdf.drawString(left, 16 * mm, 'Prix exprimés en euros, toutes taxes comprises, figés au moment de la commande.')
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()
