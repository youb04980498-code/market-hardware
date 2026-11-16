"""Logistics indicators and alerts (step 7, ADR 0016). SQL on the inventory schema only.

Indicators are computed over a period on the parcels' own dates: shipped_at for the payment-to-shipment delay
(a parcel is opened when its payment is captured), delivered_at for the on-time rate (delivered no later
than the carrier's promise). One aggregation per measure, grouped by warehouse with a grand total
(GROUPING SETS), served by the partial indexes of migration 020. TEST warehouses (created by tests and load
tests) are left out unless include_test is set, like the warehouse summary.
"""

INDICATORS = '''
WITH shipped AS (
  SELECT warehouse_id, count(*) AS shipped,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM shipped_at - created_at) / 3600) AS ship_hours_p50,
    percentile_cont(0.9) WITHIN GROUP (ORDER BY extract(epoch FROM shipped_at - created_at) / 3600) AS ship_hours_p90
  FROM inventory.shipments WHERE shipped_at >= %(start)s AND shipped_at < %(end)s AND (%(include_test)s OR warehouse_id IN (SELECT warehouse_id FROM inventory.warehouses WHERE classification <> 'TEST'))
  GROUP BY GROUPING SETS ((warehouse_id), ())),
delivered AS (
  SELECT warehouse_id, count(*) AS delivered, count(*) FILTER (WHERE delivered_at <= promised_at) AS on_time,
    count(*) FILTER (WHERE delivery_attempts > 1) AS second_attempts
  FROM inventory.shipments WHERE status = 'DELIVERED' AND delivered_at >= %(start)s AND delivered_at < %(end)s
    AND (%(include_test)s OR warehouse_id IN (SELECT warehouse_id FROM inventory.warehouses WHERE classification <> 'TEST'))
  GROUP BY GROUPING SETS ((warehouse_id), ())),
returned AS (
  SELECT warehouse_id, count(*) AS returned
  FROM inventory.shipments WHERE status = 'RETURNED' AND updated_at >= %(start)s AND updated_at < %(end)s
    AND (%(include_test)s OR warehouse_id IN (SELECT warehouse_id FROM inventory.warehouses WHERE classification <> 'TEST'))
  GROUP BY GROUPING SETS ((warehouse_id), ())),
keys AS (SELECT warehouse_id FROM shipped UNION SELECT warehouse_id FROM delivered UNION SELECT warehouse_id FROM returned)
SELECT k.warehouse_id, w.name AS warehouse_name, w.city AS warehouse_city,
  coalesce(s.shipped, 0) AS shipped, s.ship_hours_p50, s.ship_hours_p90,
  coalesce(d.delivered, 0) AS delivered, coalesce(d.on_time, 0) AS on_time,
  coalesce(d.second_attempts, 0) AS second_attempts, coalesce(r.returned, 0) AS returned
FROM keys k
LEFT JOIN inventory.warehouses w ON w.warehouse_id = k.warehouse_id
LEFT JOIN shipped s ON s.warehouse_id IS NOT DISTINCT FROM k.warehouse_id
LEFT JOIN delivered d ON d.warehouse_id IS NOT DISTINCT FROM k.warehouse_id
LEFT JOIN returned r ON r.warehouse_id IS NOT DISTINCT FROM k.warehouse_id
ORDER BY k.warehouse_id NULLS FIRST
'''


ALERTS = '''
SELECT s.shipment_id, s.order_id, s.warehouse_id, w.name AS warehouse_name, s.status, s.created_at, s.shipped_at,
  s.promised_at, s.delivery_attempts, s.tracking_number,
  CASE WHEN s.status IN ('PENDING','PICKING','PACKED') THEN 'PAID_NOT_SHIPPED' ELSE 'LATE_DELIVERY' END AS kind,
  CASE WHEN s.status IN ('PENDING','PICKING','PACKED') THEN s.created_at + make_interval(hours => %(hours)s)
       ELSE s.promised_at END AS alert_since
FROM inventory.shipments s JOIN inventory.warehouses w USING (warehouse_id)
WHERE s.status NOT IN ('DELIVERED','RETURNED','CANCELLED') AND (%(include_test)s OR w.classification <> 'TEST')
  AND ((s.status IN ('PENDING','PICKING','PACKED') AND s.created_at < now() - make_interval(hours => %(hours)s))
    OR (s.status IN ('SHIPPED','IN_TRANSIT','OUT_FOR_DELIVERY','DELIVERY_FAILED') AND s.promised_at < now()))
ORDER BY alert_since DESC, s.shipment_id DESC LIMIT %(limit)s
'''

ALERT_COUNTS = '''
SELECT count(*) FILTER (WHERE status IN ('PENDING','PICKING','PACKED')
                          AND created_at < now() - make_interval(hours => %(hours)s)) AS paid_not_shipped,
       count(*) FILTER (WHERE status IN ('SHIPPED','IN_TRANSIT','OUT_FOR_DELIVERY','DELIVERY_FAILED')
                          AND promised_at < now()) AS late_delivery
FROM inventory.shipments WHERE status NOT IN ('DELIVERED','RETURNED','CANCELLED') AND (%(include_test)s OR warehouse_id IN (SELECT warehouse_id FROM inventory.warehouses WHERE classification <> 'TEST'))
'''


def indicators(conn, start, end, include_test=False) -> list[dict]:
    return conn.execute(INDICATORS, {'start': start, 'end': end, 'include_test': include_test}).fetchall()


def alerts(conn, hours, limit, include_test=False) -> list[dict]:
    return conn.execute(ALERTS, {'hours': hours, 'limit': limit, 'include_test': include_test}).fetchall()


def alert_counts(conn, hours, include_test=False) -> dict:
    return conn.execute(ALERT_COUNTS, {'hours': hours, 'include_test': include_test}).fetchone()
