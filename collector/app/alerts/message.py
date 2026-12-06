"""Alert message text, built from the deterministic statistics only (no LLM
in the alert path), so it's instant, free and never invented. Every value a
sender controls goes through clean() before it reaches a chat message."""

from __future__ import annotations

OPENED = "opened"
STILL_FIRING = "still_firing"
RESOLVED = "resolved"


# Characters a sender could use to break out of `code` spans or to write
# Slack control sequences (<!channel>, <https://...|label>) into a message.
_UNSAFE = str.maketrans({"`": "'", "<": "‹", ">": "›"})


def clean(value):
    """Service names, routes, releases, hosts, consumer ids and models come
    from whoever holds an ingest key: neutralized before they reach chat."""
    if isinstance(value, str):
        return value.translate(_UNSAFE)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


def _ms(value) -> str:
    return "—" if value is None else f"{value:.0f}ms"


def _pct(value) -> str:
    return "—" if value is None else f"{value:.1%}"


def _format_slo(event: str, service_name: str, details: dict) -> str:
    slo, status = details["slo"], details["status"]
    scope = f"`{slo['route']}`" if slo.get("route") else "all routes"
    if slo["objective"] == "availability":
        goal = f"{slo['target']:.2%} of requests without errors"
    else:
        goal = f"{slo['target']:.2%} of requests under {slo['latency_threshold_ms']:.0f}ms"
    if event == RESOLVED:
        return f"✅ *Resolved* — SLO `{slo['name']}` (`{service_name}`) is no longer burning its error budget."
    speed = "Fast" if status["state"] == "fast_burn" else "Slow"
    icon = "🔥" if status["state"] == "fast_burn" else "🟠"
    burns = status["burn_rates"]
    budget = status["budget_remaining"]
    sli = status["sli"]
    return "\n".join([
        f"{icon} *{speed} burn* — SLO `{slo['name']}` on `{service_name}` {scope} ({goal}, {slo['window_days']}d)",
        f"• burning error budget {burns['1h']:g}× (1h) / {burns['5m']:g}× (5m) / {burns['6h']:g}× (6h) the sustainable rate",
        f"• SLI {'—' if sli is None else f'{sli:.3%}'} · "
        f"{'—' if budget is None else f'{max(budget, 0):.0%}'} of the error budget left",
    ])


def _usd(value) -> str:
    if value is None:
        return "—"
    if value >= 1:
        return f"${value:,.2f}"
    return "$" + f"{value:.4f}".rstrip("0").rstrip(".")


def _format_llm_cost(event: str, service_name: str, route: str, details: dict) -> str:
    if event == RESOLVED:
        return f"✅ *Resolved* — LLM cost on `{service_name}` `{route}` is back within its normal range."
    icon = "💸" if event == OPENED else "🟠"
    title = "LLM cost spike" if event == OPENED else "LLM cost still high"
    why = "cost per request" if details.get("cause") == "unit_cost" else "request volume"
    lines = [
        f"{icon} *{title}* — `{service_name}` `{route}` ({details['day_of_week']} {details['hour_range']} UTC)",
        f"• {_usd(details['observed_cost_usd'])} this hour vs {_usd(details['baseline_cost_usd'])} usual "
        f"(+{_usd(details['extra_cost_usd'])}) · {_usd(details['observed_cost_per_1k_requests'])} vs "
        f"{_usd(details['baseline_cost_per_1k_requests'])} per 1k requests",
        f"• driven by {why}",
    ]
    for driver in (details.get("drivers") or [])[:3]:
        lines.append(f"• {driver['text']}")
    mix = details.get("model_mix")
    if mix:
        lines.append(f"• {mix['text']}")
    return "\n".join(lines)


def _release_line(context: dict) -> str | None:
    if not context.get("is_new_release"):
        return None
    line = f"• running release `{context['release']}`, first seen {context['release_first_seen_at']}"
    before, after = context.get("before"), context.get("after")
    if context.get("previous_release") and before and after:
        line += (
            f" — vs `{context['previous_release']}`: errors {_pct(before['error_rate'])} → "
            f"{_pct(after['error_rate'])}, p95 {_ms(before['p95_ms'])} → {_ms(after['p95_ms'])}"
        )
    return line


def _traces_line(details: dict) -> str | None:
    traces = details.get("trace_ids") or []
    return "• traces: " + ", ".join(f"`{t}`" for t in traces[:3]) if traces else None


def _format_client_errors(event: str, service_name: str, route: str, details: dict) -> str:
    if event == RESOLVED:
        return f"✅ *Resolved* — `{service_name}` `{route}` client errors are back to normal."
    icon = "🟡" if event == OPENED else "🟠"
    title = "Client error spike" if event == OPENED else "Client errors still high"
    lines = [
        f"{icon} *{title}* — `{service_name}` `{route}` ({details['day_of_week']} {details['hour_range']} UTC, "
        f"z={details['z_score']})",
        f"• {details['status_code']} on {_pct(details['observed_share'])} of requests vs "
        f"{_pct(details['baseline_share'])} usual ({details['observed_count']:,} of {details['requests']:,})",
    ]
    others = [s for s in details.get("statuses") or [] if s["status_code"] != details["status_code"]]
    if others:
        lines.append("• also " + ", ".join(f"{s['status_code']} {_pct(s['observed_share'])}" for s in others))
    release = _release_line(details.get("release_context") or {})
    if release:
        lines.append(release)
    traces = _traces_line(details)
    if traces:
        lines.append(traces)
    return "\n".join(lines)


def format_text(event: str, service_name: str, route: str, details: dict, dashboard_url: str | None = None) -> str:
    """The one message every channel is built from: sent as is to Slack and
    Discord (both render the *bold* / `code` subset closely enough), turned
    into an Adaptive Card for Teams, and stripped of markup for PagerDuty,
    Opsgenie and email."""
    service_name, route, details = clean(service_name), clean(route), clean(details)
    if details.get("kind") in ("slo", "llm_cost", "client_errors"):
        if details["kind"] == "slo":
            text = _format_slo(event, service_name, details)
        elif details["kind"] == "client_errors":
            text = _format_client_errors(event, service_name, route, details)
        else:
            text = _format_llm_cost(event, service_name, route, details)
        return f"{text}\n<{dashboard_url}|Open dashboard>" if dashboard_url and event != RESOLVED else text
    if event == RESOLVED:
        return f"✅ *Resolved* — `{service_name}` `{route}` is back within its normal range."

    icon = "🔴" if event == OPENED else "🟠"
    title = "Anomaly" if event == OPENED else "Still anomalous"
    lines = [
        f"{icon} *{title}* — `{service_name}` `{route}` "
        f"({details['day_of_week']} {details['hour_range']} UTC, z={details['z_score']})",
        f"• error rate {_pct(details['observed_error_rate'])} vs {_pct(details['baseline_error_rate'])} usual · "
        f"p95 {_ms(details['observed_p95_ms'])} vs {_ms(details['baseline_p95_ms'])} usual",
    ]
    release = _release_line(details.get("release_context") or {})
    if release:
        lines.append(release)
    for hint in details.get("hints") or []:
        lines.append(f"• {hint['text']}")
    affected = details.get("affected_consumers")
    if affected and affected.get("affected"):
        line = f"• {affected['affected']} of {affected['active']} consumers got errors"
        top = affected.get("top") or []
        if top:
            line += " — most: " + ", ".join(f"`{c['consumer_id']}` ({c['errors']})" for c in top[:3])
        lines.append(line)
    traces = _traces_line(details)
    if traces:
        lines.append(traces)
    if dashboard_url:
        lines.append(f"<{dashboard_url}|Open dashboard>")
    return "\n".join(lines)


def plain(text: str) -> str:
    """The message without chat markup, for email and incident titles."""
    return text.replace("*", "").replace("`", "")


def body_lines(text: str) -> tuple[str, list[str]]:
    """(title, detail lines) of a message, without the dashboard link line."""
    lines = [line for line in text.split("\n") if not line.startswith("<")]
    return lines[0], lines[1:]
