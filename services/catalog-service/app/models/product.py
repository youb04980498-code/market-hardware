"""Shape of a published document in MongoDB market_catalog.products (see data/schemas/mongodb)."""
from datetime import datetime
from typing import Any, TypedDict


class ProductDocument(TypedDict, total=False):
    product_id: int
    sku: str
    name: str
    description: str
    brand: str
    category: str
    price_cents: int
    currency: str
    active: bool
    attributes: dict[str, Any]
    source_version: str
    source_revision: int
    publication_version: int
    publication_digest: str
    published_at: datetime
    source_system: str
    validation_status: str
    technical_validation_version: str
    sync_state: str
