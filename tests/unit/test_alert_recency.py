from datetime import UTC, datetime, timedelta

from market_analytics.alerts import recent

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


def test_live_failure_is_alerted():
    assert recent((NOW - timedelta(hours=1)).isoformat(), NOW, 24)


def test_imported_history_is_not_alerted():
    assert not recent('2025-11-28T12:30:00+00:00', NOW, 24)
    assert not recent('2025-11-28T12:30:00Z', NOW, 24)


def test_naive_timestamps_are_utc_and_zero_disables_the_window():
    assert recent(datetime(2026, 11, 13, 11, 30), NOW, 24)
    assert recent('2020-01-01T00:00:00+00:00', NOW, 0)
