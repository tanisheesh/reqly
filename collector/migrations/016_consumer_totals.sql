-- Rollups that stay fast at tens of millions of events.
--
-- The consumers panel and LLM cost read raw events for 24h and 7d windows
-- (exact, current to the second). At 10 million events a week that took
-- 3-15 s (consumers) and 5 s (LLM, even with no LLM calls at all).
--
-- 1. The hourly rollups answer in real time: rows not materialized yet (the
--    last hour or so) are read from request_events and merged in, so a 24h
--    or 7d window can read the rollup and still be current.
-- 2. consumer_totals_1hour: one row per (hour, service, consumer) with a
--    latency sketch, so the top consumers and their p95 come from ~170 rows
--    per consumer a week instead of every event. consumer_usage_1hour (per
--    route and method) is still there for the per-route views. Like
--    api_latency_1min it needs the TimescaleDB Toolkit; without it the
--    collector keeps reading raw events for these windows. The collector
--    fills it from the raw events at startup (seed_empty_aggregates).

ALTER MATERIALIZED VIEW consumer_usage_1hour SET (timescaledb.materialized_only = false);
ALTER MATERIALIZED VIEW llm_usage_1hour SET (timescaledb.materialized_only = false);
ALTER MATERIALIZED VIEW llm_usage_splits_1hour SET (timescaledb.materialized_only = false);

DO $migration$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'timescaledb_toolkit') THEN
        RAISE NOTICE 'timescaledb_toolkit not installed; skipping consumer_totals_1hour';
        RETURN;
    END IF;

    EXECUTE $view$
        CREATE MATERIALIZED VIEW IF NOT EXISTS consumer_totals_1hour
        WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
        SELECT
            time_bucket('1 hour', time) AS bucket,
            service_name,
            consumer_id,
            count(*) AS request_count,
            count(*) FILTER (WHERE is_error) AS error_count,
            max(time) AS last_seen,
            uddsketch(1000, 0.005, duration_ms) AS latency
        FROM request_events
        GROUP BY bucket, service_name, consumer_id
        WITH NO DATA
    $view$;

    PERFORM add_continuous_aggregate_policy('consumer_totals_1hour',
        start_offset => INTERVAL '3 hours',
        end_offset => INTERVAL '1 hour',
        schedule_interval => INTERVAL '15 minutes',
        if_not_exists => TRUE
    );
    PERFORM add_retention_policy('consumer_totals_1hour', INTERVAL '90 days', if_not_exists => TRUE);
END
$migration$;
