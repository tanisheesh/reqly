"""Starlette and Litestar integrations, and ASGI cancellation. Each test makes
real requests through the framework and checks the events that reach a fake
collector."""

import asyncio

from support import shipped_events, summary

import reqly

# --------------------------------------------------------------- Starlette

def test_starlette_records_route_templates_including_mounts(fake_collector):
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Mount, Route
    from starlette.testclient import TestClient

    async def user(request):
        return JSONResponse({"id": request.path_params["user_id"]})

    async def item(request):
        return JSONResponse({})

    app = Starlette(routes=[
        Route("/users/{user_id}", user),
        Mount("/api/v1", routes=[Route("/items/{item_id:int}", item, methods=["POST"])]),
    ])
    url, batches = fake_collector
    client = reqly.instrument(app, service_name="s", collector_url=url, flush_interval_seconds=999)
    try:
        tc = TestClient(app)
        tc.get("/users/42")
        tc.post("/api/v1/items/7")
        tc.get("/nope")
        events = shipped_events(client, batches)
    finally:
        client.shutdown()

    assert summary(events) == [
        ("GET", "/users/{user_id}", 200, False),
        ("POST", "/api/v1/items/{item_id:int}", 200, False),
        ("GET", "__unmatched__", 404, False),
    ]


def test_fastapi_mounted_sub_app_gets_the_mount_prefix(fake_collector):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    sub = FastAPI()

    @sub.get("/items/{item_id}")
    def item(item_id: int):
        return {"id": item_id}

    router = APIRouter(prefix="/v2")

    @router.get("/users/{user_id}")
    def user(user_id: int):
        return {"id": user_id}

    app = FastAPI()
    app.include_router(router)
    app.mount("/api", sub)
    url, batches = fake_collector
    client = reqly.instrument(app, service_name="s", collector_url=url, flush_interval_seconds=999)
    try:
        tc = TestClient(app)
        tc.get("/api/items/3")
        tc.get("/v2/users/9")
        events = shipped_events(client, batches)
    finally:
        client.shutdown()

    assert [e["route"] for e in events] == ["/api/items/{item_id}", "/v2/users/{user_id}"]


def test_subclassed_fastapi_app_is_detected_as_fastapi():
    from fastapi import FastAPI

    class MyApp(FastAPI):
        pass

    assert reqly._detect_framework(MyApp()) == "fastapi"


# ---------------------------------------------------------------- Litestar

def test_litestar_records_path_templates_and_errors(fake_collector):
    from litestar import Litestar, get
    from litestar.params import FromPath
    from litestar.testing import TestClient

    @get("/items/{item_id:int}")
    async def item(item_id: FromPath[int]) -> dict:
        return {"id": item_id}

    @get("/boom")
    async def boom() -> dict:
        raise RuntimeError("kaboom")

    app = Litestar([item, boom])
    url, batches = fake_collector
    client = reqly.instrument(app, service_name="s", collector_url=url, flush_interval_seconds=999)
    assert reqly._detect_framework(app) == "litestar"
    try:
        with TestClient(app=app) as tc:
            tc.get("/items/5")
            tc.get("/boom")
            tc.get("/missing")
        events = shipped_events(client, batches)
    finally:
        client.shutdown()

    assert summary(events) == [
        ("GET", "/items/{item_id}", 200, False),
        ("GET", "/boom", 500, True),
        ("GET", "__unmatched__", 404, False),
    ]


def test_asgi_request_cancelled_before_responding_is_499_not_an_error():
    from reqly.core.client import ReqlyClient
    from reqly.core.config import Config
    from reqly.integrations.fastapi import ReqlyASGIMiddleware

    recorded = []

    class Client(ReqlyClient):
        def record_request(self, **kw):
            recorded.append(kw)

    async def slow_app(scope, receive, send):
        await asyncio.sleep(60)

    client = Client(Config(service_name="t", collector_url="http://127.0.0.1:9", flush_interval_seconds=999))
    middleware = ReqlyASGIMiddleware(slow_app, client=client)

    async def run():
        task = asyncio.create_task(middleware({"type": "http", "method": "GET", "path": "/x"}, None, None))
        await asyncio.sleep(0.01)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass  # the cancellation this test makes

    try:
        asyncio.run(run())
    finally:
        client.shutdown()
    assert recorded[0]["status_code"] == 499 and recorded[0]["error"] is False
