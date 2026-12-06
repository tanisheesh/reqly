"""Overlapping requests each keep their own LLM usage and consumer: the
per-request state lives in contextvars, so neither asyncio tasks nor
threadpool workers can see another request's tokens."""

import asyncio
import random

import httpx
from fastapi import FastAPI

import reqly


def test_overlapping_requests_keep_their_own_usage():
    app = FastAPI()

    @app.get("/async/{n}")
    async def async_route(n: int):
        for _ in range(3):  # interleaves with the other requests
            await asyncio.sleep(random.random() / 200)
            reqly.record_llm_usage(f"m{n % 7}", input_tokens=n, output_tokens=1)
        return {}

    @app.get("/sync/{n}")
    def sync_route(n: int):  # runs on the threadpool
        reqly.record_llm_usage(f"m{n % 7}", input_tokens=3 * n, output_tokens=1)
        return {}

    client = reqly.instrument(app, service_name="concurrency", collector_url="http://127.0.0.1:1",
                              flush_interval_seconds=999, max_queue_size=10_000,
                              consumer=lambda info: info.path, hash_consumer=False)
    assert client is not None
    events = []
    add = client._buffer.add
    client._buffer.add = lambda event: (events.append(event), add(event))

    async def traffic():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            await asyncio.gather(*(http.get(f"/{kind}/{n}") for n in range(1, 101) for kind in ("async", "sync")))

    asyncio.run(traffic())
    client.shutdown()
    assert len(events) == 200
    for event in events:
        n = int(event.consumer_id.rsplit("/", 1)[1])
        assert (event.llm_model, event.llm_input_tokens) == (f"m{n % 7}", 3 * n), event.consumer_id
