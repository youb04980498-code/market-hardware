"""SQL on the clickstream tables of the analytics database (step 8). Read-only."""

# Daily funnel: generated history where it exists, otherwise the live sessions closed that day (UTC).
DAILY = '''
WITH live AS (
  SELECT (ended_at AT TIME ZONE 'UTC')::date AS day, count(*) AS sessions, sum(product_views) AS product_views,
    count(*) FILTER (WHERE cart_adds > 0) AS cart_sessions,
    count(*) FILTER (WHERE cart_adds > 0 AND reached_checkout) AS checkout_sessions,
    count(*) FILTER (WHERE cart_adds > 0 AND order_id IS NOT NULL) AS orders,
    count(*) FILTER (WHERE abandoned) AS abandoned_carts,
    coalesce(sum(cart_value_cents) FILTER (WHERE abandoned), 0) AS abandoned_value_cents, 'live' AS source
  FROM clickstream_sessions WHERE ended_at >= %(start)s AND ended_at < %(end)s GROUP BY 1)
SELECT day, sessions, product_views, cart_sessions, checkout_sessions, orders, abandoned_carts,
  abandoned_value_cents, source FROM clickstream_daily WHERE day >= %(start)s::date AND day < %(end)s::date
UNION ALL
SELECT * FROM live WHERE day NOT IN (SELECT day FROM clickstream_daily)
ORDER BY day
'''

ABANDONED = '''
SELECT s.session_id, s.user_id, s.started_at, s.ended_at, s.cart_value_cents, s.reached_checkout, s.source,
  coalesce(jsonb_agg(jsonb_build_object('product_id', i.product_id, 'quantity', i.quantity,
    'unit_price_cents', i.unit_price_cents) ORDER BY i.product_id) FILTER (WHERE i.product_id IS NOT NULL), '[]') AS items
FROM clickstream_sessions s LEFT JOIN abandoned_cart_items i USING (session_id)
WHERE s.abandoned AND s.ended_at >= %(start)s AND s.ended_at < %(end)s
GROUP BY s.session_id ORDER BY s.ended_at DESC LIMIT %(limit)s
'''


def daily(conn, start, end) -> list[dict]:
    return conn.execute(DAILY, {'start': start, 'end': end}).fetchall()


def abandoned(conn, start, end, limit) -> list[dict]:
    return conn.execute(ABANDONED, {'start': start, 'end': end, 'limit': limit}).fetchall()
