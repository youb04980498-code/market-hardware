"""Step 12d: the on-demand SQL engine only reads (statement guard, views, reports). No services, no DuckDB."""
import pytest

from market_lakehouse.sql import (
    CURATED,
    GOLD,
    REPORTS,
    QueryRefused,
    check_read_only,
    view_statements,
)


@pytest.mark.parametrize('statement', [
    'SELECT * FROM overview',
    'with t as (select 1) select * from t',
    'DESCRIBE product_performance',
    'SUMMARIZE orders',
    "SELECT 'drop table x; copy y' AS text",   # forbidden words inside a literal are data
    'SELECT 1 -- delete everything\n',
    'SELECT 1;',
])
def test_read_statements_are_accepted(statement):
    assert check_read_only(statement) == statement


@pytest.mark.parametrize('statement', [
    "COPY (SELECT 1) TO 's3://market-lakehouse/consumption/x.parquet'",
    "ATTACH 'other.db'",
    'INSTALL spatial',
    'CREATE TABLE t AS SELECT 1',
    "SET s3_access_key_id = 'root'",
    'SELECT 1; DROP VIEW overview',
    "CREATE SECRET admin (TYPE S3, KEY_ID 'root', SECRET 'x')",
    'SELECT * FROM overview WHERE 1=1 /* ; */; DELETE FROM orders',
    'PRAGMA version',
    "SELECT * FROM read_csv('x') ; INSERT INTO t VALUES (1)",
])
def test_writes_settings_and_multiple_statements_are_refused(statement):
    with pytest.raises(QueryRefused):
        check_read_only(statement)


def test_every_delta_table_gets_a_current_and_a_history_view():
    statements = view_statements()
    for name in [*CURATED, *GOLD]:
        assert any(s.startswith(f'CREATE VIEW {name} AS') for s in statements)
        assert any(s.startswith(f'CREATE VIEW history_{name} AS') for s in statements)
    assert all(s.startswith('CREATE VIEW') for s in statements), 'the engine only defines views'
    assert all("delta_scan('s3://" in s for s in statements if 'history_' in s and 'FROM delta_scan' in s)


def test_built_in_reports_pass_the_guard():
    for statement in REPORTS.values():
        check_read_only(statement)
