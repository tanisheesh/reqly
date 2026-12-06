"""The weekly report's input (hourly seasonal data) and its stored reports."""

from __future__ import annotations

from datetime import date

import asyncpg


async def get_hourly_seasonal_data(pool: asyncpg.Pool, service_name: str) -> list[dict]:
    """Trailing 8 weeks of hourly error-rate + p95 latency, used by the
    anomaly detector to build a day-of-week x hour-of-day baseline.
    """
    rows = await pool.fetch(
        """
        SELECT bucket, route, request_count, error_count, error_rate, p95_ms
        FROM route_errors_1hour
        WHERE service_name = $1 AND bucket > now() - interval '8 weeks'
        ORDER BY bucket
        """,
        service_name,
    )
    return [dict(r) for r in rows]


async def save_insight_report(
    pool: asyncpg.Pool,
    service_name: str,
    week_start: date,
    anomalies_json: str,
    report_text: str,
) -> None:
    await pool.execute(
        """
        INSERT INTO insight_reports (service_name, week_start, anomalies_json, report_text)
        VALUES ($1, $2, $3::jsonb, $4)
        ON CONFLICT (service_name, week_start)
        DO UPDATE SET anomalies_json = EXCLUDED.anomalies_json,
                      report_text = EXCLUDED.report_text,
                      generated_at = now()
        """,
        service_name,
        week_start,
        anomalies_json,
        report_text,
    )


async def get_latest_insight_report(pool: asyncpg.Pool, service_name: str) -> dict | None:
    row = await pool.fetchrow(
        """
        SELECT service_name, week_start, anomalies_json, report_text, generated_at
        FROM insight_reports
        WHERE service_name = $1
        ORDER BY week_start DESC
        LIMIT 1
        """,
        service_name,
    )
    return dict(row) if row else None
