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


def mail_settings():
    """SMTP server of the confirmation e-mails (step 21). Locally Mailpit, which keeps every message and relays
    nothing: no e-mail leaves the machine."""
    config = env()
    return {'host': config.get('SMTP_HOST', '127.0.0.1'), 'port': int(config.get('SMTP_PORT', '1025')),
            'sender': config.get('MAIL_FROM', 'Market Hardware <commandes@market-hardware.example>'),
            'timeout': float(config.get('SMTP_TIMEOUT_SECONDS', '10')),
            'shop_url': config.get('SHOP_PUBLIC_URL', 'http://localhost:8080')}


def decline_above_cents():
    """Simulated issuer limit (PAYMENT_DECLINE_ABOVE_CENTS); 0, unset or invalid disables it."""
    try:
        return max(0, int(env().get('PAYMENT_DECLINE_ABOVE_CENTS') or 0))
    except ValueError:
        return 0
