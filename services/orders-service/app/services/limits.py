"""Per-customer purchase limits on offers (step 4). The database enforces them on every order line."""
import psycopg

from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import limits


def create(body):
    if body.starts_at.tzinfo is None or body.ends_at.tzinfo is None or body.ends_at <= body.starts_at:
        fail(422, 'INVALID_LIMIT_PERIOD', 'The end must follow the start, with a timezone')
    with transaction() as conn:
        return limits.insert(conn, body)


def deactivate(limit_id):
    with transaction() as conn:
        row = limits.deactivate(conn, limit_id)
    if row is None:
        fail(404, 'PURCHASE_LIMIT_NOT_FOUND', 'Purchase limit not found')
    return row


def listing():
    with transaction() as conn:
        return {'items': limits.listing(conn)}


def database_refusal(exc):
    """Maps the migration 017 refusal (raised while writing the order lines) to an API error."""
    if isinstance(exc, psycopg.errors.CheckViolation) and 'Purchase limit exceeded' in str(exc):
        fail(409, 'PURCHASE_LIMIT_EXCEEDED', 'Purchase limit per customer reached for a product of this offer')
