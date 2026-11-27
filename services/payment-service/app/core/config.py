"""Payment service identity and settings. Simulation controls exist only when COMMERCE_TESTING=1."""
from market_common.common import env

SERVICE = 'payments'


def testing_enabled():
    return env().get('COMMERCE_TESTING') == '1'


def invoice_settings():
    """MinIO location of invoice PDFs (step 20). Credentials come from scripts/configure-invoices.py via .env."""
    config = env()
    return {'endpoint': config.get('INVOICE_S3_ENDPOINT', 'http://127.0.0.1:9000'),
            'bucket': config.get('INVOICE_BUCKET', 'market-invoices'),
            'access_key': config.get('INVOICE_STORE_ACCESS_KEY'), 'secret_key': config.get('INVOICE_STORE_SECRET_KEY')}


def decline_above_cents():
    """Simulated issuer limit (PAYMENT_DECLINE_ABOVE_CENTS); 0, unset or invalid disables it."""
    try:
        return max(0, int(env().get('PAYMENT_DECLINE_ABOVE_CENTS') or 0))
    except ValueError:
        return 0
