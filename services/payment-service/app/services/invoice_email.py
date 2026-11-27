"""Order confirmation e-mail with the invoice attached (step 21, ADR 0027).

The Message-ID is derived from the invoice, so a message sent again after a crash (between the SMTP
acceptance and the database update) carries the same identity: mail clients show it once.
"""
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from html import escape

from .invoice_pdf import lines, money

DOMAIN = 'market-hardware.example'


def message_id(invoice):
    return f'<invoice-{invoice["invoice_id"]}.{invoice["invoice_number"]}@{DOMAIN}>'


def build(invoice, order, contact, pdf, settings):
    name = ' '.join(part for part in (contact.get('first_name'), contact.get('last_name')) if part) or None
    link = f'{settings["shop_url"].rstrip("/")}/account/orders/{order["order_id"]}'
    rows = lines(order)
    message = EmailMessage()
    message['Subject'] = f'Votre commande n° {order["order_id"]} est confirmée (facture {invoice["invoice_number"]})'
    message['From'] = settings['sender']
    message['To'] = formataddr((name or '', contact['email']))
    message['Date'] = format_datetime(invoice['issued_at'])
    message['Message-ID'] = message_id(invoice)
    message['X-Market-Invoice'] = invoice['invoice_number']
    greeting = f'Bonjour {contact.get("first_name") or ""},'.replace(' ,', ',')
    confirmed = (f'Votre paiement de {money(invoice["total_cents"])} est confirmé pour la commande '
                 f'n° {order["order_id"]}. Votre facture {invoice["invoice_number"]} est jointe à ce message.')
    text = [greeting, '', confirmed, '']
    text += [f'- {row["label"]} × {row["quantity"]} : {money(row["total_cents"])}' for row in rows]
    if order.get('discount_cents'):
        text.append(f'- Remise : -{money(order["discount_cents"])}')
    text += [f'- Frais de port : {money(order.get("shipping_cents") or 0)}',
             f'Total payé : {money(invoice["total_cents"])}', '', f'Suivre la commande : {link}', '',
             'Market Hardware (boutique de démonstration)']
    message.set_content('\n'.join(text))
    items = ''.join(f'<tr><td>{escape(row["label"])} × {row["quantity"]}</td>'
                    f'<td style="text-align:right">{money(row["total_cents"])}</td></tr>' for row in rows)
    message.add_alternative(
        f'<p>{escape(greeting)}</p><p>Votre paiement de <strong>{money(invoice["total_cents"])}</strong> est confirmé '
        f'pour la commande n° {order["order_id"]}. Votre facture <strong>{escape(invoice["invoice_number"])}</strong> '
        f'est jointe à ce message.</p><table>{items}</table><p>Total payé : '
        f'<strong>{money(invoice["total_cents"])}</strong></p><p><a href="{escape(link)}">Suivre la commande</a></p>'
        '<p style="color:#666">Market Hardware (boutique de démonstration)</p>', subtype='html')
    message.add_attachment(pdf, maintype='application', subtype='pdf', filename=f'{invoice["invoice_number"]}.pdf')
    return message
