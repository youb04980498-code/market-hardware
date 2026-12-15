-- Finitions (ADR 0016, panel deferred at step 7): count calls and time of every PL/pgSQL function, triggers included,
-- so Grafana can show the cost of the business rules measured at step 2. Applies to new sessions of market_db.
-- pg_stat_user_functions is readable by market_monitor (pg_monitor) for postgres-exporter.
ALTER DATABASE market_db SET track_functions = 'pl';
