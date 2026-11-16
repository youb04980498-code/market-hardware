"""Logistics dashboard and alerts for the staff (step 7, ADR 0016).

Computed live by the stock service, which owns the parcels: the analytics pipeline rereads the whole database
on every cycle and does not finish with the volume dataset, so alerts computed there would never fire.
Two alerts, as asked by the EFREI brief extension:
  PAID_NOT_SHIPPED  a paid order's parcel is still in the warehouse (PENDING, PICKING, PACKED) after
                    LOGISTICS_ALERT_HOURS (default 24) since the payment opened it;
  LATE_DELIVERY     a parcel on its way is past the carrier's promise and not delivered.
"""
from datetime import UTC, date, datetime, time, timedelta

from market_common.common import env

from ..core.database import transaction
from ..exceptions.errors import fail
from ..repositories import logistics, shipments

MAX_DAYS = 400


def alert_hours() -> int:
    return max(1, int(env().get('LOGISTICS_ALERT_HOURS', '24')))


def period(start: date | None, end: date | None):
    """[start, end) in UTC days. Default: the last 30 days, today included."""
    end = end or (datetime.now(UTC).date() + timedelta(days=1))
    start = start or end - timedelta(days=30)
    if start >= end:
        fail(422, 'INVALID_PERIOD', 'The period end must follow its start')
    if (end - start).days > MAX_DAYS:
        fail(422, 'INVALID_PERIOD', f'The period cannot exceed {MAX_DAYS} days')
    return datetime.combine(start, time(), UTC), datetime.combine(end, time(), UTC)


def indicator(row) -> dict:
    delivered = row['delivered'] if row else 0
    return {
        'shipped': row['shipped'] if row else 0,
        'ship_hours_p50': round(row['ship_hours_p50'], 1) if row and row['ship_hours_p50'] is not None else None,
        'ship_hours_p90': round(row['ship_hours_p90'], 1) if row and row['ship_hours_p90'] is not None else None,
        'delivered': delivered,
        'on_time_rate': round(row['on_time'] / delivered, 4) if delivered else None,
        'second_attempt_rate': round(row['second_attempts'] / delivered, 4) if delivered else None,
        'returned': row['returned'] if row else 0,
    }


def overview(start: date | None, end: date | None, include_test: bool = False) -> dict:
    begins, ends = period(start, end)
    hours = alert_hours()
    with transaction() as conn:
        rows = logistics.indicators(conn, begins, ends, include_test)
        open_parcels = shipments.open_counts(conn, include_test)
        counts = logistics.alert_counts(conn, hours, include_test)
    total = next((r for r in rows if r['warehouse_id'] is None), None)
    return {
        'include_test': include_test,
        'period': {'start': begins.date().isoformat(), 'end': ends.date().isoformat(), 'end_exclusive': True},
        'open_parcels': open_parcels,
        'alerts': {'paid_not_shipped': counts['paid_not_shipped'], 'late_delivery': counts['late_delivery'],
                   'threshold_hours': hours},
        'total': indicator(total),
        'warehouses': [{'warehouse_id': r['warehouse_id'], 'warehouse_name': r['warehouse_name'],
                        'warehouse_city': r['warehouse_city'], **indicator(r)}
                       for r in rows if r['warehouse_id'] is not None],
    }


def alerts(limit: int, include_test: bool = False) -> dict:
    hours = alert_hours()
    with transaction() as conn:
        rows = logistics.alerts(conn, hours, limit, include_test)
        counts = logistics.alert_counts(conn, hours, include_test)
    return {'threshold_hours': hours, 'counts': counts, 'items': rows}
