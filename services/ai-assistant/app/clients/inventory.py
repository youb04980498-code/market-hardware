"""Sellable stock read from Inventory (PostgreSQL is the reference; never inferred from Neo4j)."""
from market_common.common import remote

from ..core.config import SERVICE


def operational_stock(product_ids):
    """({(product_id, warehouse_id): available}, {warehouse_id: (name, city)}, checked_at)."""
    body = remote(SERVICE, 'inventory', 'POST', '/internal/stock/operational', body={'product_ids': sorted(product_ids)})
    stock = {(int(r['product_id']), int(r['warehouse_id'])): int(r['available']) for r in body['items']}
    names = {int(r['warehouse_id']): (r['name'], r['city']) for r in body['items']}
    return stock, names, body['checked_at']
