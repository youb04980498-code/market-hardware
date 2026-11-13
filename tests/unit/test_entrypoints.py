"""The service-owned modules resolve locally and expose their executable app/main."""
import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('module,symbol', [
    ('auth_service.main', 'app'),
    ('orders_service.main', 'app'),
    ('stock_service.main', 'app'),
    ('payment_service.main', 'app'),
    ('catalog_service.main', 'app'),
    ('analytics_service.main', 'app'),
    ('product_sync.main', 'main'),
    ('outbox_publisher.main', 'main'),
    ('checkout_saga.main', 'main'),
    ('log_retention.main', 'main'),
    ('market_lakehouse.main', 'main'),
])
def test_entrypoint_identity(module, symbol):
    implementation = importlib.import_module(module)
    assert Path(implementation.__file__).resolve().is_relative_to(ROOT)
    assert callable(getattr(implementation, symbol))
