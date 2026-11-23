"""MongoDB reads on market_catalog.products. Only READY projections are visible."""
from graphql import GraphQLError

from ..exceptions.errors import bad_input
from ..schemas.graphql import ProductPage, product_type


class Catalogue:
    def __init__(self, client):
        self.products = client.market_catalog.products

    def get(self, predicate, include_inactive=False):
        document = self.products.find_one({**predicate, 'sync_state': 'READY',
            **({} if include_inactive else {'active': True})}, {'_id': 0})
        return product_type(document) if document else None

    def listing(self, category=None, brand=None, min_price_cents=None, max_price_cents=None,
                search=None, page=1, page_size=20, include_inactive=False, sort=None):
        if page < 1 or page > 10000 or page_size < 1 or page_size > 100:
            bad_input('Page must be 1..10000 and pageSize 1..100')
        if any(price is not None and price < 0 for price in [min_price_cents, max_price_cents]):
            raise GraphQLError('Prices must be nonnegative integer cents')
        if min_price_cents is not None and max_price_cents is not None and min_price_cents > max_price_cents:
            raise GraphQLError('minPriceCents cannot exceed maxPriceCents')
        predicate = {'sync_state': 'READY'}
        if not include_inactive:
            predicate['active'] = True
        if category:
            predicate['category'] = category.value
        if brand is not None:
            if not brand.strip() or len(brand) > 100:
                raise GraphQLError('Brand must contain 1..100 characters')
            predicate['brand'] = brand.strip()
        if search is not None:
            if not search.strip() or len(search) > 100:
                raise GraphQLError('Search must contain 1..100 characters')
            predicate['$text'] = {'$search': search.strip()}
        price = {}
        if min_price_cents is not None:
            price['$gte'] = min_price_cents
        if max_price_cents is not None:
            price['$lte'] = max_price_cents
        if price:
            predicate['price_cents'] = price
        total = self.products.count_documents(predicate, maxTimeMS=5000)
        rows = self.products.find(predicate, {'_id': 0}).sort(sort_keys(sort)).skip((page - 1) * page_size).limit(page_size).max_time_ms(5000)
        return ProductPage(items=[product_type(row) for row in rows], total=total, page=page,
                           page_size=page_size, has_next=page * page_size < total)

    def active_source(self, product_id):
        return self.products.find_one({'product_id': product_id, 'sync_state': 'READY', 'active': True})

    def active_publication(self, product_id, version, digest):
        return self.products.find_one({'product_id': product_id, 'active': True, 'sync_state': 'READY',
            'publication_version': version, 'publication_digest': digest})

    def distinct(self, field, category=None):
        predicate = {'sync_state': 'READY', 'active': True}
        if category:
            predicate['category'] = category.value
        return sorted(self.products.distinct(field, predicate))


def sort_keys(sort):
    """Mongo sort of a listing. BESTSELLERS (step 18): best sellers first, by their rank in their category,
    then every other product in catalogue order; a product never ranked has no `bestseller` field."""
    if sort is not None and sort.value == 'bestsellers':
        return [('bestseller', -1), ('sales_rank', 1), ('product_id', 1)]
    return [('product_id', 1)]
