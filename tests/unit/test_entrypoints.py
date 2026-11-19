"""The service-owned modules resolve locally and expose their executable app/main."""
import importlib
import tomllib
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
    ('market_lakehouse.batch', 'main'),
])
def test_entrypoint_identity(module, symbol):
    implementation = importlib.import_module(module)
    assert Path(implementation.__file__).resolve().is_relative_to(ROOT)
    assert callable(getattr(implementation, symbol))


def test_distribution_includes_every_nested_package():
    """Editable imports must not hide subpackages missing from ordinary wheel installs."""
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['tool']['setuptools']
    expected = set()
    for package, folder in config['package-dir'].items():
        source = ROOT / folder
        expected.add(package)
        for initializer in source.rglob('__init__.py'):
            relative = initializer.parent.relative_to(source)
            if relative.parts:
                expected.add(package + '.' + '.'.join(relative.parts))
    declared = set(config['packages'])
    assert declared == expected, {'missing': sorted(expected - declared), 'stale': sorted(declared - expected)}
