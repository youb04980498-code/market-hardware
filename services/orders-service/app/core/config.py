"""Orders service identity and settings. Testing controls exist only when COMMERCE_TESTING=1."""
from market_common.common import env

SERVICE = 'orders'
MAX_TOTAL_CENTS = 1000000000000


def catalog_url():
    return env().get('CATALOG_URL', 'http://catalog-graphql:8080/graphql')


def testing_enabled():
    return env().get('COMMERCE_TESTING') == '1'
