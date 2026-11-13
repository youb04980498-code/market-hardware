"""Server-side price snapshot: every line uses the published catalogue price, never the client hint."""
from decimal import Decimal

from ..clients import catalog
from ..core.config import MAX_TOTAL_CENTS
from ..exceptions.errors import fail


def snapshot(body):
    ids = [item.product_id for item in body.items]
    if len(set(ids)) != len(ids):
        fail(422, 'DUPLICATE_PRODUCT', 'Each product must appear once in the cart')
    products = catalog.published_products(ids)
    lines = []
    currencies = set()
    total = Decimal(0)
    for index, item in enumerate(body.items):
        product = products.get('p' + str(index))
        if not product or not product['active']:
            fail(422, 'PRODUCT_UNAVAILABLE', 'Every ordered product must be published and active')
        price = product['priceCents']
        if type(price) is not int or price < 0:
            fail(503, 'INVALID_CATALOGUE_PRICE', 'Catalogue price is invalid')
        total += Decimal(price) * Decimal(item.quantity)
        currencies.add(product['currency'])
        lines.append({'product_id': item.product_id, 'quantity': item.quantity, 'unit_price_cents': price,
            'sku': product['sku'], 'product_name': product['name'], 'currency': product['currency'],
            'publication_version': product['publicationVersion'], 'warehouse_id': body.warehouse_id,
            'category': product.get('category')})
    if len(currencies) != 1 or total > Decimal(MAX_TOTAL_CENTS):
        fail(422, 'INVALID_TOTAL', 'Cart must have one currency and a supported total')
    return {'items': lines, 'total_cents': int(total), 'currency': currencies.pop()}


def stock_lines(lines):
    return [{k: line[k] for k in ['product_id', 'warehouse_id', 'quantity']} for line in lines]
