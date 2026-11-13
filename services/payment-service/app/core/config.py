"""Payment service identity and settings. Simulation controls exist only when COMMERCE_TESTING=1."""
from market_common.common import env

SERVICE = 'payments'


def testing_enabled():
    return env().get('COMMERCE_TESTING') == '1'


def decline_above_cents():
    """Simulated issuer limit (PAYMENT_DECLINE_ABOVE_CENTS); 0, unset or invalid disables it."""
    try:
        return max(0, int(env().get('PAYMENT_DECLINE_ABOVE_CENTS') or 0))
    except ValueError:
        return 0
