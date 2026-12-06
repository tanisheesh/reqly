import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.rate_limit import Limiter, RateLimitExceeded, rate_limit_exceeded_handler


def _app(limiter: Limiter) -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    @app.get("/one/{item}")
    @limiter.limit("5/minute")  # outer: per IP
    @limiter.limit(lambda key: "1/minute" if key == "slow" else "3/minute", key_func=lambda r: r.headers.get("k", ""))
    async def one(request: Request, item: int):
        return {"item": item}

    return app


def test_stacked_limits_each_apply_and_the_429_says_which():
    limiter = Limiter(key_func=lambda request: "ip")
    client = TestClient(_app(limiter))
    assert client.get("/one/7", headers={"k": "slow"}).json() == {"item": 7}  # params still reach the endpoint
    blocked = client.get("/one/7", headers={"k": "slow"})
    assert blocked.status_code == 429 and blocked.json() == {"error": "Rate limit exceeded: 1 per 1 minute"}
    assert [client.get("/one/1", headers={"k": "fast"}).status_code for _ in range(4)] == [200, 200, 200, 429]
    # the per-IP limit (5/minute) counted every request that reached it
    assert client.get("/one/1", headers={"k": "other"}).status_code == 429
    limiter.reset()
    assert client.get("/one/1", headers={"k": "slow"}).status_code == 200


def test_a_limited_endpoint_without_a_request_parameter_fails_loudly():
    limiter = Limiter(key_func=lambda request: "ip")

    @limiter.limit("1/minute")
    async def endpoint(item: int):
        return item

    import asyncio

    with pytest.raises(TypeError, match="request: Request"):
        asyncio.run(endpoint(item=1))
