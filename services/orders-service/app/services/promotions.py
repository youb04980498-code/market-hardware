"""Promotion codes: server-side discount calculation, checkout redemption and staff administration.

The discount is computed here from the published prices (never from the client) and the database
re-checks it at commit (migration 016): usage limit, validity window, minimum cart, cap, one use per
customer, and the release of the use when the order fails, is cancelled or refunded.
"""
from datetime import UTC, datetime

import psycopg

from market_common.common import now

from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import promos


def normalize(code):
    return code.strip().upper()


def discount_for(promo, targets, items, at):
    """Returns the discount in cents for this cart, or fails with the precise reason.

    Eligible lines are all lines, or only the targeted products/categories. Percentages round down to
    the cent, so the customer is never charged less than the code allows."""
    if not promo or not promo['active']:
        fail(422, 'PROMO_CODE_INVALID', 'Unknown or inactive promotion code')
    if at < promo['starts_at'] or at >= promo['ends_at']:
        fail(422, 'PROMO_CODE_EXPIRED', 'Promotion code is not valid at this date')
    if promo['max_uses'] is not None and promo['used_count'] >= promo['max_uses']:
        fail(409, 'PROMO_CODE_EXHAUSTED', 'Promotion code usage limit reached')
    subtotal = sum(line['quantity'] * line['unit_price_cents'] for line in items)
    if subtotal < promo['min_subtotal_cents']:
        fail(422, 'PROMO_MINIMUM_NOT_REACHED', 'Cart is below the promotion minimum')
    products = {t['product_id'] for t in targets if t['product_id'] is not None}
    categories = {t['category'] for t in targets if t['category'] is not None}
    eligible = sum(line['quantity'] * line['unit_price_cents'] for line in items
                   if not targets or line['product_id'] in products or line.get('category') in categories)
    if promo['kind'] == 'FREE_SHIPPING':  # no product discount; the shipping step checks a fee is due
        if eligible <= 0:
            fail(422, 'PROMO_NOT_APPLICABLE', 'Promotion code does not apply to this cart')
        return 0
    if promo['kind'] == 'PERCENT':
        discount = eligible * promo['value'] // 100
    else:
        discount = min(promo['value'], eligible)
    if discount <= 0:
        fail(422, 'PROMO_NOT_APPLICABLE', 'Promotion code does not apply to this cart')
    return discount


def quote(code, snapshot, user):
    """Read-only check used by cart validation and before the checkout transaction."""
    with transaction() as conn:
        promo = promos.by_code(conn, normalize(code))
        targets = promos.targets(conn, promo['code_id']) if promo else []
        discount = discount_for(promo, targets, snapshot['items'], now())
        if promo['once_per_customer'] and promos.active_use(conn, promo['code_id'], user['user_id']):
            fail(409, 'PROMO_ALREADY_USED', 'Promotion code already used by this customer')
    return {'code': promo['code'], 'code_id': promo['code_id'], 'kind': promo['kind'], 'discount_cents': discount}


def database_refusal(exc):
    """Maps a refusal raised at insert or commit by the migration 016 rules to an API error."""
    if isinstance(exc, psycopg.errors.UniqueViolation) and 'promo_once_per_customer' in str(exc):
        fail(409, 'PROMO_ALREADY_USED', 'Promotion code already used by this customer')
    if isinstance(exc, psycopg.errors.CheckViolation) and 'Promo code unavailable' in str(exc):
        fail(409, 'PROMO_CODE_EXHAUSTED', 'Promotion code is no longer available')
    raise exc


def create(body):
    if body.ends_at <= body.starts_at:
        fail(422, 'INVALID_PROMO_PERIOD', 'The end must follow the start')
    if body.kind == 'PERCENT' and body.value > 100:
        fail(422, 'INVALID_PROMO_VALUE', 'A percentage cannot exceed 100')
    if (body.kind == 'FREE_SHIPPING') != (body.value == 0):
        fail(422, 'INVALID_PROMO_VALUE', 'Free shipping has no value; other codes need a positive value')
    if body.starts_at.tzinfo is None or body.ends_at.tzinfo is None:
        fail(422, 'INVALID_PROMO_PERIOD', 'Dates require a timezone')
    with transaction() as conn:
        if promos.insert(conn, body) is None:
            fail(409, 'PROMO_CODE_EXISTS', 'This code already exists')
    return next(row for row in listing() if row['code'] == body.code.upper())


def deactivate(code):
    with transaction() as conn:
        if promos.deactivate(conn, normalize(code)) is None:
            fail(404, 'PROMO_CODE_NOT_FOUND', 'Promotion code not found')
    return next(row for row in listing() if row['code'] == normalize(code))


def listing():
    with transaction() as conn:
        rows = promos.listing(conn)
    at = datetime.now(UTC)
    for row in rows:
        row['state'] = ('INACTIVE' if not row['active'] else 'SCHEDULED' if at < row['starts_at']
                        else 'EXPIRED' if at >= row['ends_at']
                        else 'EXHAUSTED' if row['max_uses'] is not None and row['used_count'] >= row['max_uses'] else 'ACTIVE')
    return rows
