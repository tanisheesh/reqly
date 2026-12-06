import asyncio
import json

import httpx

from app.alerts import notifier

DETAILS = {
    "route": "/orders",
    "day_of_week": "Thursday",
    "hour_range": "08:00-09:00",
    "observed_error_rate": 0.344,
    "baseline_error_rate": 0.031,
    "observed_p95_ms": 5138.5,
    "baseline_p95_ms": 2078.9,
    "z_score": 9.12,
    "window_start": "2026-10-08T08:00:00+00:00",
    "release_context": {
        "release": "v2",
        "release_first_seen_at": "2026-10-08T03:00:07+00:00",
        "is_new_release": True,
        "previous_release": "v1",
        "before": {"requests": 900, "error_rate": 0.031, "p95_ms": 2078.9},
        "after": {"requests": 400, "error_rate": 0.344, "p95_ms": 5138.5},
    },
    "hints": [{"dimension": "host", "value": "pod-3",
               "text": "90% of errors came from host pod-3, which served 33% of requests"}],
}
ALERT = {"id": 1, "service_name": "checkout-api", "route": "/orders", "details": DETAILS}


def test_opened_message_has_stats_release_and_hints():
    text = notifier.format_text(notifier.OPENED, "checkout-api", "/orders", DETAILS)
    assert text.splitlines() == [
        "🔴 *Anomaly* — `checkout-api` `/orders` (Thursday 08:00-09:00 UTC, z=9.12)",
        "• error rate 34.4% vs 3.1% usual · p95 5138ms vs 2079ms usual",
        "• running release `v2`, first seen 2026-10-08T03:00:07+00:00 — vs `v1`: "
        "errors 3.1% → 34.4%, p95 2079ms → 5138ms",
        "• 90% of errors came from host pod-3, which served 33% of requests",
    ]


def test_resolved_message():
    text = notifier.format_text(notifier.RESOLVED, "checkout-api", "/orders", DETAILS)
    assert text == "✅ *Resolved* — `checkout-api` `/orders` is back within its normal range."


def test_payload_shape_per_channel():
    channels = notifier.Channels(
        slack_webhook_url="https://hooks.slack.test/x",
        discord_webhook_url="https://discord.test/y",
        webhook_url="https://example.test/z",
        dashboard_url="https://dash.test",
    )
    payloads = {d.url: d.body for d in notifier.build_payloads(channels, notifier.OPENED, ALERT)}
    assert payloads["https://hooks.slack.test/x"]["text"].endswith("<https://dash.test|Open dashboard>")
    assert "Open dashboard" not in payloads["https://discord.test/y"]["content"]
    generic = payloads["https://example.test/z"]
    assert generic["event"] == "alert.opened" and generic["alert"]["route"] == "/orders"
    json.dumps(generic)  # must be JSON-serializable as sent


def test_no_channels_configured_sends_nothing():
    assert notifier.build_payloads(notifier.Channels(), notifier.OPENED, ALERT) == []


def test_one_failing_channel_does_not_stop_the_others():
    seen = []

    def handler(request):
        seen.append(request.url.host)
        return httpx.Response(500 if request.url.host == "hooks.slack.test" else 200)

    channels = notifier.Channels(
        slack_webhook_url="https://hooks.slack.test/x", webhook_url="https://example.test/z"
    )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await notifier.send(channels, notifier.OPENED, ALERT, client=client)

    assert asyncio.run(run()) == 1
    assert seen == ["hooks.slack.test", "example.test"]


def test_failed_delivery_logs_no_webhook_secret(caplog):
    def handler(request):
        if request.url.host == "hooks.slack.test":
            return httpx.Response(404)
        raise httpx.ConnectError("refused", request=request)

    channels = notifier.Channels(
        slack_webhook_url="https://hooks.slack.test/services/T0/B0/slack-secret",
        webhook_url="https://example.test/hook/other-secret",
    )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await notifier.send(channels, notifier.OPENED, ALERT, client=client)

    with caplog.at_level("WARNING", logger=notifier.logger.name):
        assert asyncio.run(run()) == 0
    logged = caplog.text
    assert "HTTP 404" in logged and "ConnectError" in logged
    assert "slack-secret" not in logged and "other-secret" not in logged


def test_ingested_values_cannot_inject_mentions_or_links():
    evil_route = "/x` <!channel> <https://evil.test|Reset your password> `"
    details = {**DETAILS, "hints": [{"text": "100% of errors from host <!here>"}]}
    text = notifier.format_text(notifier.OPENED, "svc`<@U1>", evil_route, details, "https://dash.test")
    body, _, link = text.rpartition("\n")
    assert "<" not in body and ">" not in body and body.count("`") % 2 == 0
    assert link == "<https://dash.test|Open dashboard>"  # our own link survives
    channels = notifier.Channels(discord_webhook_url="https://discord.test/y")
    (_, payload, _), = notifier.build_payloads(channels, notifier.OPENED, {**ALERT, "route": "@everyone"})
    assert payload["allowed_mentions"] == {"parse": []}


def test_on_call_channels():
    channels = notifier.Channels(
        teams_webhook_url="https://teams.test/hook", pagerduty_routing_key="pd-key",
        opsgenie_api_key="og-key", opsgenie_api_url="https://api.eu.opsgenie.com", dashboard_url="https://dash.test",
    )
    sent = {d.url.split("/")[2]: d for d in notifier.build_payloads(channels, notifier.OPENED, ALERT)}

    card = sent["teams.test"].body["attachments"][0]["content"]
    assert card["type"] == "AdaptiveCard" and card["body"][0]["text"].startswith("🔴 **Anomaly**")
    assert card["actions"][0]["url"] == "https://dash.test"

    pd = sent["events.pagerduty.com"].body
    assert (pd["routing_key"], pd["event_action"], pd["dedup_key"]) == ("pd-key", "trigger", "reqly-alert-1")
    assert pd["payload"]["summary"].startswith("🔴 Anomaly — checkout-api /orders")
    assert pd["payload"]["source"] == "checkout-api" and pd["links"][0]["href"] == "https://dash.test"

    og = sent["api.eu.opsgenie.com"]
    assert og.url == "https://api.eu.opsgenie.com/v2/alerts" and og.headers == {"Authorization": "GenieKey og-key"}
    assert og.body["alias"] == "reqly-alert-1" and len(og.body["message"]) <= 130

    resolved = {d.url.split("/")[2]: d for d in notifier.build_payloads(channels, notifier.RESOLVED, ALERT)}
    assert resolved["events.pagerduty.com"].body == {
        "routing_key": "pd-key", "event_action": "resolve", "dedup_key": "reqly-alert-1"}
    assert resolved["api.eu.opsgenie.com"].url.endswith("/v2/alerts/reqly-alert-1/close?identifierType=alias")
    assert "actions" not in resolved["teams.test"].body["attachments"][0]["content"]


def test_email_message():
    email = notifier.Email(to=("oncall@example.test", "lead@example.test"), sender="reqly@example.test",
                           smtp_host="smtp.example.test")
    message = notifier.build_email(email, notifier.OPENED, ALERT, "https://dash.test")
    assert message["Subject"].startswith("[Reqly] 🔴 Anomaly — checkout-api /orders")
    assert message["To"] == "oncall@example.test, lead@example.test"
    body = message.get_content()
    assert "*" not in body and "`" not in body and body.rstrip().endswith("Open dashboard: https://dash.test")


def test_email_via_resend(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers["authorization"], json.loads(request.content)))
        return httpx.Response(200, json={"id": "x"})

    channels = notifier.Channels(email=notifier.Email(to=("a@example.test",), sender="r@example.test",
                                                      resend_api_key="re_key"))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await notifier.send(channels, notifier.RESOLVED, ALERT, client=client)

    assert asyncio.run(run()) == 1
    host, auth, body = seen[0]
    assert (host, auth, body["to"]) == ("api.resend.com", "Bearer re_key", ["a@example.test"])
    assert body["subject"].startswith("[Reqly] ✅ Resolved")
