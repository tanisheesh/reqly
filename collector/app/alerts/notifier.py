"""Alert messages and delivery: Slack, Discord, Microsoft Teams, PagerDuty,
Opsgenie, a generic webhook and email.

The message text comes from message.py; OPENED, STILL_FIRING, RESOLVED and
format_text are re-exported here for the callers that send.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any, NamedTuple

import httpx

from .message import OPENED, RESOLVED, STILL_FIRING, body_lines, clean, format_text, plain

logger = logging.getLogger("reqly.collector")

__all__ = ["OPENED", "RESOLVED", "STILL_FIRING", "Channels", "Email", "build_email", "build_payloads",
           "channels_from_settings", "format_text", "send"]


@dataclass(frozen=True)
class Email:
    """SMTP, or Resend's API when resend_api_key is set."""

    to: tuple[str, ...]
    sender: str
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = field(default=None, repr=False)
    smtp_starttls: bool = True
    resend_api_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Channels:
    slack_webhook_url: str | None = None
    discord_webhook_url: str | None = None
    webhook_url: str | None = None
    dashboard_url: str | None = None
    teams_webhook_url: str | None = None
    pagerduty_routing_key: str | None = field(default=None, repr=False)
    opsgenie_api_key: str | None = field(default=None, repr=False)
    opsgenie_api_url: str = "https://api.opsgenie.com"
    email: Email | None = None

    @property
    def any(self) -> bool:
        return bool(
            self.slack_webhook_url or self.discord_webhook_url or self.webhook_url or self.teams_webhook_url
            or self.pagerduty_routing_key or self.opsgenie_api_key or self.email
        )


def channels_from_settings(settings) -> Channels:
    email = None
    if settings.alert_email_to and settings.alert_email_from and (settings.smtp_host or settings.resend_api_key):
        email = Email(
            to=tuple(settings.alert_email_to), sender=settings.alert_email_from,
            smtp_host=settings.smtp_host, smtp_port=settings.smtp_port, smtp_username=settings.smtp_username,
            smtp_password=settings.smtp_password, smtp_starttls=settings.smtp_starttls,
            resend_api_key=settings.resend_api_key,
        )
    return Channels(
        slack_webhook_url=settings.alert_slack_webhook_url,
        discord_webhook_url=settings.alert_discord_webhook_url,
        webhook_url=settings.alert_webhook_url,
        dashboard_url=settings.dashboard_url,
        teams_webhook_url=settings.alert_teams_webhook_url,
        pagerduty_routing_key=settings.alert_pagerduty_routing_key,
        opsgenie_api_key=settings.alert_opsgenie_api_key,
        opsgenie_api_url=settings.alert_opsgenie_api_url,
        email=email,
    )


class Delivery(NamedTuple):
    url: str
    body: dict
    headers: dict | None = None


def _teams_card(text: str, dashboard_url: str | None, event: str) -> dict:
    """A Teams Workflows ("When a Teams webhook request is received") message
    with an Adaptive Card. Cards use **bold**, so *bold* is doubled."""
    title, details = body_lines(text)
    body: list[dict[str, Any]] = [{"type": "TextBlock", "text": title.replace("*", "**"), "wrap": True, "weight": "Bolder"}]
    body += [{"type": "TextBlock", "text": line.replace("*", "**"), "wrap": True, "spacing": "Small"} for line in details]
    card: dict[str, Any] = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard", "version": "1.4", "body": body,
    }
    if dashboard_url and event != RESOLVED:
        card["actions"] = [{"type": "Action.OpenUrl", "title": "Open dashboard", "url": dashboard_url}]
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


def _incident_key(alert: dict) -> str:
    """One PagerDuty incident / Opsgenie alert per Reqly alert: re-sends
    update it and the resolve closes it."""
    return f"reqly-alert-{alert['id']}"


def build_payloads(channels: Channels, event: str, alert: dict) -> list[Delivery]:
    """The HTTP deliveries for the configured channels (email is sent
    separately). `alert` has service_name, route, details and
    id/opened_at/resolved_at."""
    text = format_text(event, alert["service_name"], alert["route"], alert["details"], channels.dashboard_url)
    title = plain(body_lines(text)[0])
    payloads: list[Delivery] = []
    if channels.slack_webhook_url:
        payloads.append(Delivery(channels.slack_webhook_url, {"text": text}))
    if channels.discord_webhook_url:
        # Discord has no <url|label> links; drop that line.
        payloads.append(Delivery(channels.discord_webhook_url, {
            "content": text.split("\n<")[0],
            "allowed_mentions": {"parse": []},  # no @everyone / role pings from data
        }))
    if channels.teams_webhook_url:
        payloads.append(Delivery(channels.teams_webhook_url, _teams_card(text, channels.dashboard_url, event)))
    if channels.pagerduty_routing_key:
        body: dict[str, Any] = {
            "routing_key": channels.pagerduty_routing_key,
            "event_action": "resolve" if event == RESOLVED else "trigger",
            "dedup_key": _incident_key(alert),
        }
        if event != RESOLVED:
            body["payload"] = {
                "summary": title[:1024], "source": clean(alert["service_name"]), "severity": "error",
                "component": clean(alert["route"]), "group": alert.get("kind") or "anomaly",
                "custom_details": {"message": plain(text.split("\n<")[0]), "details": clean(alert["details"])},
            }
            if channels.dashboard_url:
                body["links"] = [{"href": channels.dashboard_url, "text": "Open dashboard"}]
        payloads.append(Delivery("https://events.pagerduty.com/v2/enqueue", body))
    if channels.opsgenie_api_key:
        api = channels.opsgenie_api_url.rstrip("/")
        headers = {"Authorization": f"GenieKey {channels.opsgenie_api_key}"}
        if event == RESOLVED:
            payloads.append(Delivery(
                f"{api}/v2/alerts/{_incident_key(alert)}/close?identifierType=alias", {"source": "Reqly"}, headers,
            ))
        else:  # the same alias again just bumps the existing alert's count
            payloads.append(Delivery(f"{api}/v2/alerts", {
                "message": title[:130], "alias": _incident_key(alert), "source": "Reqly", "priority": "P2",
                "description": plain(text)[:15000], "entity": clean(alert["service_name"]),
                "details": {"service": clean(alert["service_name"]), "route": clean(alert["route"]),
                            "kind": alert.get("kind") or "anomaly"},
            }, headers))
    if channels.webhook_url:
        payloads.append(Delivery(channels.webhook_url, {"event": f"alert.{event}", "text": text, "alert": alert}))
    return payloads


def build_email(email: Email, event: str, alert: dict, dashboard_url: str | None) -> EmailMessage:
    text = format_text(event, alert["service_name"], alert["route"], alert["details"], None)
    message = EmailMessage()
    message["Subject"] = f"[Reqly] {plain(body_lines(text)[0])}"[:200]
    message["From"] = email.sender
    message["To"] = ", ".join(email.to)
    body = plain(text)
    if dashboard_url and event != RESOLVED:
        body += f"\n\nOpen dashboard: {dashboard_url}"
    message.set_content(body)
    return message


def _send_smtp(email: Email, message: EmailMessage) -> None:
    with smtplib.SMTP(email.smtp_host or "localhost", email.smtp_port, timeout=10) as smtp:
        if email.smtp_starttls:
            smtp.starttls()
        if email.smtp_username:
            smtp.login(email.smtp_username, email.smtp_password or "")
        smtp.send_message(message)


async def _send_email(email: Email, message: EmailMessage, client: httpx.AsyncClient) -> None:
    if email.resend_api_key:
        response = await client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {email.resend_api_key}"},
            json={"from": email.sender, "to": list(email.to), "subject": message["Subject"],
                  "text": message.get_content()},
        )
        response.raise_for_status()
    else:
        await asyncio.to_thread(_send_smtp, email, message)


def _describe(exc: Exception) -> str:
    """A delivery error for the log, without the URL: webhook URLs carry their
    secret in the path (Slack, Discord, Teams), and httpx puts the full URL in
    the text of a status error."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.HTTPError):
        return type(exc).__name__
    return f"{type(exc).__name__}: {exc}"


async def send(channels: Channels, event: str, alert: dict, client: httpx.AsyncClient | None = None) -> int:
    """Delivers to every configured channel; returns how many succeeded. A
    failing channel is logged and doesn't stop the others."""
    payloads = build_payloads(channels, event, alert)
    if not payloads and channels.email is None:
        return 0
    own_client = client is None
    client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
    delivered = 0
    try:
        for url, body, headers in payloads:
            try:
                response = await client.post(url, json=body, headers=headers)
                response.raise_for_status()
                delivered += 1
            except httpx.HTTPError as exc:
                logger.warning("alert delivery failed (%s): %s", url.split("/")[2], _describe(exc))
        if channels.email is not None:
            try:
                await _send_email(channels.email, build_email(channels.email, event, alert, channels.dashboard_url), client)
                delivered += 1
            except (httpx.HTTPError, OSError, smtplib.SMTPException) as exc:
                logger.warning("alert email failed: %s", _describe(exc))
    finally:
        if own_client:
            await client.aclose()
    return delivered
