"""GraphQL resolvers for /graphql. Public reads only: catalogue authoring belongs to the PIM."""
import logging

import strawberry
from graphql import GraphQLError
from graphql.execution.collect_fields import collect_subfields
from starlette.concurrency import run_in_threadpool
from strawberry.extensions import QueryDepthLimiter
from strawberry.fastapi import GraphQLRouter
from strawberry.schema.schema import StrawberryGraphQLCoreExecutionContext

from ..exceptions.errors import unavailable
from ..repositories.products import Catalogue
from ..schemas.graphql import (
    Category,
    CompatibilityCandidate,
    Product,
    ProductPage,
    ProductSort,
    identifier,
)
from ..services.compatibility import compatible_products

LOG = logging.getLogger('catalog-graphql')


def read(info, operation, *args, **kwargs):
    try:
        return operation(info.context['catalogue'], *args, **kwargs)
    except GraphQLError:
        raise
    except Exception as exc:  # noqa: BLE001 -- public boundary masks dependency details
        LOG.error('Catalogue read failed: %s', type(exc).__name__)
        unavailable()


@strawberry.type
class Query:
    @strawberry.field
    async def products(self, info: strawberry.Info, category: Category | None = None, brand: str | None = None,
                 min_price_cents: int | None = None, max_price_cents: int | None = None,
                 search: str | None = None, page: int = 1, page_size: int = 20,
                 include_inactive: bool = False, sort: ProductSort = ProductSort.CATALOGUE) -> ProductPage:
        return await run_in_threadpool(read, info, Catalogue.listing, category, brand, min_price_cents, max_price_cents, search, page, page_size, include_inactive, sort)

    @strawberry.field
    async def product(self, info: strawberry.Info, id: strawberry.ID | None = None,
                product_id: strawberry.ID | None = None, include_inactive: bool = False) -> Product | None:
        if (id is None) == (product_id is None):
            raise GraphQLError('Provide exactly one of id or productId')
        return await run_in_threadpool(read, info, Catalogue.get, {'product_id': identifier(id if id is not None else product_id)}, include_inactive)

    @strawberry.field
    async def product_by_sku(self, info: strawberry.Info, sku: str, include_inactive: bool = False) -> Product | None:
        if not sku.strip() or len(sku) > 150:
            raise GraphQLError('SKU must contain 1..150 characters')
        return await run_in_threadpool(read, info, Catalogue.get, {'sku': sku}, include_inactive)

    @strawberry.field
    async def categories(self, info: strawberry.Info) -> list[Category]:
        return [Category(value) for value in await run_in_threadpool(read, info, Catalogue.distinct, 'category')]

    @strawberry.field
    async def brands(self, info: strawberry.Info, category: Category | None = None) -> list[str]:
        return await run_in_threadpool(read, info, Catalogue.distinct, 'brand', category)

    @strawberry.field
    async def compatible_products(self, info: strawberry.Info, product_id: strawberry.ID,
                            category: Category | None = None) -> list[CompatibilityCandidate]:
        return await run_in_threadpool(read, info, compatible_products, identifier(product_id), category)


class CatalogueExecutionContext(StrawberryGraphQLCoreExecutionContext):
    def collect_subfields(self, return_type, field_details_list):
        # graphql-core 3.3.0 caches by temporary FieldDetails object IDs. Reused
        # IDs can mix selections for Product occurrences in one async operation.
        # Bounded catalogue pages can safely collect per occurrence without that cache.
        return collect_subfields(self.schema, self.fragments, self.variable_values,
                                 self.operation, return_type, field_details_list, self.hide_suggestions)


schema = strawberry.Schema(query=Query, extensions=[lambda: QueryDepthLimiter(max_depth=8)],
                           execution_context_class=CatalogueExecutionContext)


def router(context_getter):
    return GraphQLRouter(schema, context_getter=context_getter, graphql_ide='graphiql')
