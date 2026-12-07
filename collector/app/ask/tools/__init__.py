"""Read-only tools the Ask Reqly model can call.

Every tool is a fixed, parameterized query over one service: the model
picks the tool and its arguments (validated here), never SQL. Results are
small and numeric -- aggregates, never raw events -- so answers can be
traced back to the numbers they quote.
"""

from __future__ import annotations

from datetime import datetime

import asyncpg

from .common import RAW_RETENTION, ToolError, num, time_range
from .context import get_alerts, get_api_drift, get_consumers, get_llm_costs, get_slos, list_releases
from .schemas import TOOL_SCHEMAS
from .stats import compare_periods, get_breakdown, get_stats

__all__ = ["RAW_RETENTION", "TOOLS", "TOOL_SCHEMAS", "ToolError", "num", "run_tool", "time_range"]


TOOLS = {
    "get_stats": get_stats,
    "compare_periods": compare_periods,
    "get_breakdown": get_breakdown,
    "list_releases": list_releases,
    "get_alerts": get_alerts,
    "get_slos": get_slos,
    "get_api_drift": get_api_drift,
    "get_consumers": get_consumers,
    "get_llm_costs": get_llm_costs,
}

_REQUIRED = {s["function"]["name"]: s["function"]["parameters"]["required"] for s in TOOL_SCHEMAS}


async def run_tool(pool: asyncpg.Pool, service: str, name: str, args: dict, now: datetime) -> dict:
    """Runs one tool call; argument problems come back as {"error": ...}."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"error": f"unknown tool {name!r}; available: {', '.join(TOOLS)}"}
    if not isinstance(args, dict):
        return {"error": "arguments must be a JSON object"}
    missing = [arg for arg in _REQUIRED[name] if args.get(arg) in (None, "")]
    if missing:  # as the schema says: a tool never runs on defaults it doesn't document
        return {"error": f"missing required argument(s): {', '.join(missing)}"}
    try:
        return await tool(pool, service, args, now)
    except ToolError as exc:
        return {"error": str(exc)}
