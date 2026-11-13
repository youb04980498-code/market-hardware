"""Published prices from the read-only GraphQL catalogue. No SQL transaction is open during this call."""
import httpx

from market_common.common import correlation

from ..core.config import catalog_url
from ..exceptions.errors import fail


def published_products(ids):
    """Returns {'p0': product | None, ...} in the order of `ids`."""
    definitions = ','.join(f'$p{i}:ID!' for i in range(len(ids)))
    fields = ' '.join(f'p{i}:product(id:$p{i}){{productId sku name category priceCents currency active publicationVersion}}' for i in range(len(ids)))
    try:
        response = httpx.post(catalog_url(),
            json={'query': 'query(' + definitions + '){' + fields + '}',
                  'variables': {f'p{i}': str(pid) for i, pid in enumerate(ids)}},
            headers={'X-Correlation-ID': correlation()}, timeout=5, trust_env=False)
        response.raise_for_status()
        result = response.json()
        if result.get('errors'):
            raise ValueError('Catalogue failed')
    except (httpx.HTTPError, ValueError):
        fail(503, 'CATALOGUE_UNAVAILABLE', 'Published catalogue temporarily unavailable')
    return result['data']
