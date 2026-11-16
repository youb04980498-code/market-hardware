"""Orders service identity and settings. Testing controls exist only when COMMERCE_TESTING=1."""
from market_common.common import env

SERVICE = 'orders'
MAX_TOTAL_CENTS = 1000000000000


def catalog_url():
    return env().get('CATALOG_URL', 'http://catalog-graphql:8080/graphql')


def testing_enabled():
    return env().get('COMMERCE_TESTING') == '1'


def stock_precheck_enabled():
    """Sold-out refusal before creating an order (step 4). The Saga reservation stays the arbiter either way."""
    return env().get('ORDERS_STOCK_PRECHECK', '1') != '0'


def checkout_concurrency() -> int:
    """Checkouts admitted at once by one Orders process (step 6b virtual waiting room)."""
    return max(1, int(env().get('ORDERS_CHECKOUT_CONCURRENCY', '8')))


def checkout_wait_seconds() -> float:
    return max(0.0, float(env().get('ORDERS_CHECKOUT_WAIT_SECONDS', '1')))
