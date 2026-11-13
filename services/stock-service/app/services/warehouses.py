"""Warehouse registry and capacity summary. Capacity units are physical items, never guessed."""
from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import warehouses


def create(body):
    with transaction() as conn:
        existing = warehouses.by_name(conn, body.name)
        if existing:
            if any(existing[k] != v for k, v in body.model_dump().items()):
                fail(409, 'IDEMPOTENCY_CONFLICT', 'Warehouse name already identifies different values')
            return existing
        return warehouses.insert(conn, body.name, body.city, body.capacity_units, body.classification)


def summary(include_test):
    with transaction() as conn:
        return {'items': warehouses.summary(conn, include_test), 'capacity_unit': 'physical_item'}
