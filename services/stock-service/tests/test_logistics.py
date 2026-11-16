"""Logistics dashboard (step 7): period rules and indicator shaping. No database needed."""
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import HTTPException

from stock_service.services import logistics


def test_default_period_is_the_last_30_days_today_included():
    start, end = logistics.period(None, None)
    today = datetime.now(UTC).date()
    assert (start.date(), end.date()) == (today - timedelta(days=29), today + timedelta(days=1))


@pytest.mark.parametrize('start,end', [(date(2026, 1, 2), date(2026, 1, 2)), (date(2026, 1, 3), date(2026, 1, 2)),
                                       (date(2025, 1, 1), date(2026, 6, 1))])
def test_empty_reversed_or_too_long_periods_are_refused(start, end):
    with pytest.raises(HTTPException) as refused:
        logistics.period(start, end)
    assert (refused.value.status_code, refused.value.detail['code']) == (422, 'INVALID_PERIOD')


def test_rates_are_computed_on_delivered_parcels_only():
    row = {'shipped': 10, 'ship_hours_p50': 5.25, 'ship_hours_p90': 20.04, 'delivered': 8, 'on_time': 6,
           'second_attempts': 1, 'returned': 1}
    assert logistics.indicator(row) == {'shipped': 10, 'ship_hours_p50': 5.2, 'ship_hours_p90': 20.0, 'delivered': 8,
                                        'on_time_rate': 0.75, 'second_attempt_rate': 0.125, 'returned': 1}


def test_an_empty_period_has_no_invented_rate():
    assert logistics.indicator(None) == {'shipped': 0, 'ship_hours_p50': None, 'ship_hours_p90': None, 'delivered': 0,
                                         'on_time_rate': None, 'second_attempt_rate': None, 'returned': 0}
