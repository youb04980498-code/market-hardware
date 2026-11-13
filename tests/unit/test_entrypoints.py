"""The documented wrappers export the same app/main without running worker loops."""
import importlib
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize('path,module,symbol', [
    ('services/auth/main.py', 'market_commerce.auth', 'app'),
    ('services/orders/main.py', 'market_commerce.orders', 'app'),
    ('services/inventory/main.py', 'market_commerce.inventory', 'app'),
    ('services/payments/main.py', 'market_commerce.payments', 'app'),
    ('services/catalog-graphql/main.py', 'market_catalog.api', 'app'),
    ('services/analytics/main.py', 'market_analytics.api', 'app'),
    ('workers/product-sync/main.py', 'market_catalog.sync', 'main'),
    ('workers/outbox-publisher/main.py', 'market_commerce.outbox', 'main'),
    ('workers/checkout-saga/main.py', 'market_commerce.saga', 'main'),
    ('workers/log-retention/main.py', 'market_commerce.log_retention', 'main'),
    ('pipelines/lakehouse/main.py', 'market_analytics.worker', 'main'),
])
def test_entrypoint_identity(path, module, symbol):
    exported = runpy.run_path(str(ROOT / path))
    assert exported[symbol] is getattr(importlib.import_module(module), symbol)
