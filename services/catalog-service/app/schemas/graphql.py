"""Public GraphQL types (contracts/graphql/catalog.graphql) and input validation."""
from enum import Enum

import strawberry
from graphql import GraphQLError
from strawberry.scalars import JSON

from ..models.product import ProductDocument


@strawberry.enum
class Category(Enum):
    CPU = 'CPU'
    MOTHERBOARD = 'MOTHERBOARD'
    RAM = 'RAM'
    GPU = 'GPU'
    SSD = 'SSD'
    PSU = 'PSU'
    CASE = 'CASE'
    COOLER = 'COOLER'
    PERIPHERAL = 'PERIPHERAL'


@strawberry.type
class ProductImage:
    """An approved image from the PIM's DAM, served by the gateway under /media/ (immutable URL)."""
    url: str
    alt: str
    width: int | None
    height: int | None


@strawberry.type
class Product:
    product_id: strawberry.ID
    sku: str
    name: str
    description: str
    brand: str
    category: Category
    price_cents: int
    currency: str
    active: bool
    attributes: JSON
    source_version: str
    source_revision: int
    publication_version: int
    published_at: str
    source_system: str
    validation_status: str
    technical_validation_version: str
    images: list[ProductImage]
    # Step 18: best sellers computed by the analytics platform, written back to the PIM by the reverse ETL.
    bestseller: bool
    sales_rank: int | None


@strawberry.enum
class ProductSort(Enum):
    CATALOGUE = 'catalogue'
    BESTSELLERS = 'bestsellers'


@strawberry.type
class ProductPage:
    items: list[Product]
    total: int
    page: int
    page_size: int
    has_next: bool


@strawberry.type
class CompatibilityCandidate:
    product: Product
    rule: str
    rule_version: str
    provenance: str
    validation_status: str


def identifier(value):
    try:
        result = int(value)
        if result < 1 or result > 2 ** 63 - 1:
            raise ValueError
        return result
    except (ValueError, TypeError):
        raise GraphQLError('Product ID must be a positive 64-bit integer', extensions={'code': 'BAD_USER_INPUT'}) from None


def product_type(document: ProductDocument):
    fields = {field: document[field] for field in ['sku', 'name', 'brand', 'price_cents', 'currency',
        'active', 'attributes', 'source_revision', 'publication_version', 'source_system',
        'validation_status', 'technical_validation_version']}
    return Product(product_id=strawberry.ID(str(document['product_id'])),
        category=Category(document['category']), description=document.get('description', ''),
        source_version=str(document['source_version']), published_at=document['published_at'].isoformat(),
        images=[ProductImage(url=image['url'], alt=image['alt'], width=image.get('width'), height=image.get('height'))
                for image in document.get('images', []) if image.get('url')],
        bestseller=bool(document.get('bestseller', False)), sales_rank=document.get('sales_rank'), **fields)
