"""Step 14: streaming ingest cadence. Equivalence of the incremental rules with the former whole-table
rules is proven on Spark by scripts/benchmark-stream-ingest.py (same_tables)."""
import pytest

from market_lakehouse import main


@pytest.mark.parametrize('environment,expected', [
    ({}, 0),                                                        # embedded: counts every batch, as before
    ({'ANALYTICS_REFRESH_MODE': 'job'}, 60),                       # streaming only: at most once a minute
    ({'ANALYTICS_REFRESH_MODE': 'job', 'STREAM_METRICS_SECONDS': '300'}, 300),
])
def test_whole_table_counts_cadence(monkeypatch, environment, expected):
    monkeypatch.setattr(main, 'env', lambda: environment)
    assert main.metrics_interval() == expected
