"""Shape of a published document in MongoDB market_catalog.products (see data/schemas/mongodb)."""
from datetime import datetime
from typing import Any, TypedDict


class ProductImageDocument(TypedDict, total=False):
    asset_id: int
    sha256: str
    url: str
    alt: str
    content_type: str
    width: int
    height: int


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
    images: list[ProductImageDocument]
    bestseller: bool        # step 18: written back by the reverse ETL through the PIM
    sales_rank: int         # 1..10 within its category, only on best sellers
