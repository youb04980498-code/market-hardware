"""Step 12: storage/compute decoupling -- table ownership per engine, release id, refresh mode. No services."""
import datetime
import decimal
import hashlib
import json

import pytest

from market_analytics.access import (
    BATCH_TABLES,
    ENGINES,
    STREAM_TABLES,
    may_write,
    policy,
)
from market_analytics.config import BATCH_LOCK, STREAM_LOCK
from market_lakehouse.source import TRANSFORM_VERSION, normalise


def test_every_table_has_exactly_one_writing_engine():
    owners = {}
    for engine, tables in ENGINES.items():
        for table in tables:
            assert table not in owners, f'{table} written by {owners.get(table)} and {engine}'
            owners[table] = engine
    for table, engine in owners.items():  # no owned prefix contains another engine's table
        assert not [other for other, owner in owners.items() if other.startswith(table + '/') and owner != engine]


def test_policies_grant_writes_only_on_owned_prefixes():
    batch = policy('market-lakehouse', BATCH_TABLES)
    written = [r for s in batch['Statement'] if 's3:PutObject' in s['Action'] for r in s['Resource']]
    assert 'arn:aws:s3:::market-lakehouse/consumption/*' in written
    assert not any('kafka_events' in r for r in written)
    sql = policy('market-lakehouse', ENGINES['lakehouse-sql'])
    assert not [s for s in sql['Statement'] if 's3:PutObject' in s['Action'] or 's3:DeleteObject' in s['Action']]


@pytest.mark.parametrize('key,allowed', [
    ('raw/kafka_events/_delta_log/00000.json', True),
    ('raw/kafka_events/', True),
    ('raw/kafka_events_shadow/x', False),
    ('consumption/manifests/part-0.parquet', False),
])
def test_stream_engine_write_rule(key, allowed):
    assert may_write(STREAM_TABLES, key) is allowed


def test_stream_and_batch_writers_hold_distinct_locks():
    assert STREAM_LOCK[0] != BATCH_LOCK[0] and BATCH_LOCK[1] == 'ANALYTICS_BATCH_ALREADY_ACTIVE'


def test_release_id_is_unchanged_by_the_table_by_table_hash():
    data = {'orders': [{'order_id': 2, 'created_at': datetime.datetime(2026, 11, 1, tzinfo=datetime.UTC),
                        'total_cents': decimal.Decimal(10)}],
            'customers': [{'customer_key': 'é', 'x': None}], 'classification': []}
    encoded = json.dumps(data, sort_keys=True, default=str, separators=(',', ':'))
    expected = hashlib.sha256((TRANSFORM_VERSION + encoded).encode()).hexdigest()
    normalised, release_id = normalise({k: list(v) for k, v in data.items()})
    assert release_id == expected and normalised == json.loads(encoded)


def test_a_different_snapshot_gives_a_different_release():
    _, first = normalise({'orders': [{'order_id': 1}]})
    _, second = normalise({'orders': [{'order_id': 2}]})
    assert first != second


def test_refresh_mode_defaults_to_the_former_embedded_behaviour(monkeypatch):
    from market_lakehouse import main
    monkeypatch.delenv('ANALYTICS_REFRESH_MODE', raising=False)
    monkeypatch.setattr(main, 'env', dict)
    assert main.embedded_refresh() is True
    monkeypatch.setattr(main, 'env', lambda: {'ANALYTICS_REFRESH_MODE': 'job'})
    assert main.embedded_refresh() is False
