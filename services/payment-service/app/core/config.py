"""Payment service identity and settings. Simulation controls exist only when COMMERCE_TESTING=1."""
from market_common.common import env

SERVICE = 'payments'


def testing_enabled():
    return env().get('COMMERCE_TESTING') == '1'
