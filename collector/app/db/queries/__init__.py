"""SQL for the API, the alerts and the ingest path, split by what it serves.
Callers use `queries.<name>`; the submodules are an implementation detail."""

from .catalog import (
    EnvironmentFilterUnavailable,
    latency_view,
    list_environments,
    list_routes,
    list_services,
    sketches_available,
)
from .insights import get_hourly_seasonal_data, get_latest_insight_report, save_insight_report
from .series import get_error_rate_series, get_latency_series, get_status_distribution
from .traffic import (
    RELEASE_STATS_DAYS,
    get_release_markers,
    get_request_rate,
    get_top_routes,
    list_releases,
)
from .writes import (
    EVENT_COLUMNS,
    event_row,
    insert_events,
    insert_llm_splits,
    record_deployments,
    row_time,
    upsert_deployment,
)

__all__ = [
    "EVENT_COLUMNS",
    "RELEASE_STATS_DAYS",
    "EnvironmentFilterUnavailable",
    "event_row",
    "get_error_rate_series",
    "get_hourly_seasonal_data",
    "get_latency_series",
    "get_latest_insight_report",
    "get_release_markers",
    "get_request_rate",
    "get_status_distribution",
    "get_top_routes",
    "insert_events",
    "insert_llm_splits",
    "latency_view",
    "list_environments",
    "list_releases",
    "list_routes",
    "list_services",
    "record_deployments",
    "row_time",
    "save_insight_report",
    "sketches_available",
    "upsert_deployment",
]
