#!/usr/bin/env python3
"""Synthetic load generator for the Reqly demo.

Startup sequence:
  1. Wait until the collector's /v1/health returns 200.
  2. Backfill BACKFILL_WEEKS of historical data at BACKFILL_EVENTS_PER_HOUR
     events per route per hour — gives the AI Insights pipeline enough seasonal
     data to detect the Monday-morning /auth/login degradation scenario.
  3. Loop forever generating live traffic at LIVE_RPS requests per second.

Two synthetic services are instrumented: fastapi-demo and flask-demo.
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from scenarios import BACKFILL_NAMESPACE, make_event
from seed import seed_openapi, seed_slos

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("reqly.load_gen")

COLLECTOR_URL          = os.environ.get("REQLY_COLLECTOR_URL", "http://collector:8000")
INGEST_KEY             = os.environ.get("REQLY_INGEST_KEY", "demo-key")
BACKFILL_WEEKS         = int(os.environ.get("BACKFILL_WEEKS", "8"))
BACKFILL_EVENTS_PER_HOUR = int(os.environ.get("BACKFILL_EVENTS_PER_HOUR", "30"))
LIVE_RPS               = float(os.environ.get("LIVE_RPS", "2"))
BATCH_SIZE             = 500
_MAX_POST_ATTEMPTS     = 8

SERVICES = ["fastapi-demo", "flask-demo"]

# (route, method, p50_ms, p95_ms, baseline_error_rate)
ROUTES: list[tuple[str, str, float, float, float]] = [
    ("/users/{id}",    "GET",  80,   750,  0.010),
    ("/users",         "GET",  55,   380,  0.005),
    ("/users",         "POST", 130,  950,  0.020),
    ("/products/{id}", "GET",  50,   320,  0.008),
    ("/products",      "GET",  65,   480,  0.005),
    ("/auth/login",    "POST", 210,  1100, 0.030),
    ("/auth/logout",   "POST", 35,   180,  0.001),
    ("/orders/{id}",   "GET",  160,  1050, 0.015),
    ("/orders",        "POST", 290,  1900, 0.025),
    ("/health",        "GET",  4,    18,   0.000),
    ("/assistant/chat", "POST", 620,  1600, 0.010),  # calls an LLM (see _llm_usage)
]

def _post_batch(service_name: str, events: list[dict], backfill: bool = False) -> bool:
    payload = json.dumps({
        "service_name": service_name,
        "sdk_version":  "0.1.3",
        # History older than the raw retention window is only accepted as an
        # explicit backfill; the generator always sends complete hours.
        "backfill":     backfill,
        "events":       events,
    }).encode()
    req = urllib.request.Request(
        f"{COLLECTOR_URL}/v1/ingest",
        data=payload,
        headers={"Content-Type": "application/json", "X-Reqly-Key": INGEST_KEY},
        method="POST",
    )
    # The backfill sends batches faster than the collector's per-IP rate
    # limit allows, so 429 (and transient 5xx / connection errors) are
    # retried with backoff instead of silently dropping weeks of history.
    for attempt in range(_MAX_POST_ATTEMPTS):
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status < 400
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                logger.warning("ingest rejected with %s, dropping batch", exc.code)
                return False
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = float(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt
        except OSError as exc:  # URLError, a reset connection or a timeout
            logger.warning("ingest failed (%s), retrying", exc)
            delay = 2 ** attempt
        time.sleep(min(delay, 30))
    logger.warning("ingest failed after %d attempts, dropping batch", _MAX_POST_ATTEMPTS)
    return False


def wait_for_collector() -> None:
    for attempt in range(1, 61):
        try:
            with urllib.request.urlopen(f"{COLLECTOR_URL}/v1/health", timeout=5) as resp:
                if resp.status == 200:
                    logger.info("collector is ready")
                    return
        except OSError as exc:  # not up yet (URLError, refused, timed out): retry
            logger.info("waiting for collector (%d/60): %s", attempt, exc)
        else:
            logger.info("waiting for collector (%d/60)…", attempt)
        time.sleep(2)
    raise RuntimeError("collector never became healthy after 120 s")


def backfill() -> None:
    """Deterministic per (service, hour): a fixed seed and uuid5 event ids
    mean a re-run (container restart, `docker compose up` again) regenerates
    byte-identical events for every hour it overlaps, and the collector's
    ON CONFLICT (time, event_id) DO NOTHING drops them instead of
    duplicating history."""
    now   = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(weeks=BACKFILL_WEEKS)
    total_hours = int((now - start).total_seconds() // 3600)
    logger.info(
        "backfilling %d weeks (%d hours) × %d events/route/hour for %d services…",
        BACKFILL_WEEKS, total_hours, BACKFILL_EVENTS_PER_HOUR, len(SERVICES),
    )

    for service_name in SERVICES:
        batch: list[dict] = []
        shipped = 0

        for hour_offset in range(total_hours):
            hour_start = start + timedelta(hours=hour_offset)
            hour_key = f"{service_name}|{hour_start.isoformat()}"
            rng = random.Random(hour_key)
            for route, method, p50, p95, err_rate in ROUTES:
                for i in range(BACKFILL_EVENTS_PER_HOUR):
                    ts = hour_start + timedelta(seconds=rng.randint(0, 3599))
                    event_id = str(uuid.uuid5(BACKFILL_NAMESPACE, f"{hour_key}|{method} {route}|{i}"))
                    batch.append(
                        make_event(service_name, route, method, p50, p95, err_rate, ts, rng, event_id)
                    )
                    if len(batch) >= BATCH_SIZE:
                        _post_batch(service_name, batch, backfill=True)
                        shipped += len(batch)
                        batch = []

        if batch:
            _post_batch(service_name, batch, backfill=True)
            shipped += len(batch)

        logger.info("backfill done for %s — %d events sent", service_name, shipped)

    logger.info("backfill complete")


def live_loop() -> None:
    logger.info("starting live traffic at %.1f req/s across %d services", LIVE_RPS, len(SERVICES))
    sleep_s = 1.0 / LIVE_RPS
    while True:
        service_name            = random.choice(SERVICES)
        route, method, p50, p95, err_rate = random.choice(ROUTES)
        now = datetime.now(timezone.utc)
        event = make_event(service_name, route, method, p50, p95, err_rate, now)
        _post_batch(service_name, [event])
        time.sleep(sleep_s)


if __name__ == "__main__":
    wait_for_collector()
    seed_slos(COLLECTOR_URL, INGEST_KEY)
    seed_openapi(COLLECTOR_URL, INGEST_KEY, SERVICES, ROUTES)
    backfill()
    live_loop()
