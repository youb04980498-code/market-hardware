-- Step 8 (ADR 0017): clickstream sessions, abandoned carts and the daily shopping funnel (analytics database).
-- Written by the clickstream worker (Spark session windows) and by the volume loader (history); read by the API.

-- One row per closed session (30 min of inactivity), with what the shopper did.
CREATE TABLE clickstream_sessions (
 session_id uuid PRIMARY KEY,
 user_id bigint,
 started_at timestamptz NOT NULL,
 ended_at timestamptz NOT NULL CHECK (ended_at >= started_at),
 product_views integer NOT NULL CHECK (product_views >= 0),
 cart_adds integer NOT NULL CHECK (cart_adds >= 0),
 reached_checkout boolean NOT NULL,
 completed boolean NOT NULL,
 order_id bigint,
 cart_value_cents bigint NOT NULL CHECK (cart_value_cents >= 0),
 abandoned boolean NOT NULL,
 source text NOT NULL CHECK (source IN ('storefront','generator','mixed')),
 closed_at timestamptz NOT NULL DEFAULT now(),
 -- Abandoned = something left in the cart and no order placed in the session.
 CHECK (abandoned = (cart_value_cents > 0 AND NOT completed))
);
CREATE INDEX clickstream_sessions_ended ON clickstream_sessions(ended_at DESC);
CREATE INDEX clickstream_sessions_abandoned ON clickstream_sessions(ended_at DESC) WHERE abandoned;

-- Content of each abandoned cart (net of removals), for follow-up and analysis.
CREATE TABLE abandoned_cart_items (
 session_id uuid NOT NULL REFERENCES clickstream_sessions(session_id),
 product_id bigint NOT NULL,
 quantity integer NOT NULL CHECK (quantity > 0),
 unit_price_cents bigint NOT NULL CHECK (unit_price_cents >= 0),
 PRIMARY KEY (session_id, product_id)
);

-- Daily funnel. The year of history is generated with the volume dataset (no raw events for a whole year);
-- live days are computed from clickstream_sessions.
CREATE TABLE clickstream_daily (
 day date PRIMARY KEY,
 sessions integer NOT NULL CHECK (sessions >= 0),
 product_views integer NOT NULL CHECK (product_views >= 0),
 cart_sessions integer NOT NULL CHECK (cart_sessions >= 0 AND cart_sessions <= sessions),
 checkout_sessions integer NOT NULL CHECK (checkout_sessions >= 0 AND checkout_sessions <= cart_sessions),
 orders integer NOT NULL CHECK (orders >= 0 AND orders <= checkout_sessions),
 abandoned_carts integer NOT NULL CHECK (abandoned_carts = cart_sessions - orders),
 abandoned_value_cents bigint NOT NULL CHECK (abandoned_value_cents >= 0),
 source text NOT NULL CHECK (source IN ('generated_history','live'))
);

-- Two new alert types: one high-value abandoned cart, and a surge of the abandonment rate.
ALTER TABLE operational_alerts DROP CONSTRAINT operational_alerts_type_check;
ALTER TABLE operational_alerts ADD CONSTRAINT operational_alerts_type_check CHECK (type IN
 ('LOW_STOCK','PAYMENT_FAILURE','ORDER_SPIKE','WAREHOUSE_SATURATION','CART_ABANDONED','CART_ABANDONMENT_SPIKE'));

GRANT SELECT ON clickstream_sessions, abandoned_cart_items, clickstream_daily TO market_analytics_api;
