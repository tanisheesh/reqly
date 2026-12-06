"""The Django integration: real requests through Django's test client, checked
against the events that reach a fake collector."""

import asyncio

import pytest
from support import shipped_events, summary

import reqly

# ------------------------------------------------------------------ Django

def _django_views():
    from django.http import HttpResponse, JsonResponse

    def user(request, pk):
        return JsonResponse({"id": pk})

    def drf_style(request, pk):
        return JsonResponse({"id": pk})

    def boom(request):
        raise ValueError("kaboom")

    async def async_item(request, item_id):
        return HttpResponse(b"x" * 10)

    def created(request):
        reqly.record_llm_usage("gpt-4o", 7, 3)
        return HttpResponse(status=201)

    return user, drf_style, boom, async_item, created


urlpatterns = []  # filled in by the django_app fixture (this module is ROOT_URLCONF)


@pytest.fixture
def django_app(fake_collector):
    import django
    from django.conf import settings

    if not settings.configured:
        settings.configure(
            DEBUG=False,
            ALLOWED_HOSTS=["testserver"],
            ROOT_URLCONF=__name__,
            MIDDLEWARE=["reqly.integrations.django.ReqlyMiddleware"],
            SECRET_KEY="test",
            INSTALLED_APPS=[],
        )
        django.setup()

    from django.urls import include, path, re_path

    user, drf_style, boom, async_item, created = _django_views()
    urlpatterns[:] = [
        path("users/<int:pk>/", user),
        re_path(r"^api/legacy/(?P<pk>[^/.]+)/$", drf_style),
        path("boom/", boom),
        path("v2/", include([path("items/<slug:item_id>", async_item), path("orders", created)])),
    ]

    from reqly.integrations import django as reqly_django

    url, batches = fake_collector
    settings.REQLY = {"service_name": "django-svc", "collector_url": url, "flush_interval_seconds": 999}
    reqly_django._client = None
    yield batches
    if reqly_django._client is not None:
        reqly_django._client.shutdown()
        reqly_django._client = None


def test_django_sync_routes_errors_and_includes(django_app):
    from django.test import Client

    from reqly.integrations import django as reqly_django

    batches = django_app
    c = Client(raise_request_exception=False)
    c.get("/users/42/")
    c.get("/api/legacy/abc/")
    c.get("/boom/")
    c.post("/v2/orders", data=b"hello", content_type="text/plain")
    c.get("/nope/")
    events = shipped_events(reqly_django._client, batches)

    assert summary(events) == [
        ("GET", "/users/{pk}/", 200, False),
        ("GET", "/api/legacy/{pk}/", 200, False),
        ("GET", "/boom/", 500, True),
        ("POST", "/v2/orders", 201, False),
        ("GET", "__unmatched__", 404, False),
    ]
    assert events[2]["error_type"] == "ValueError"
    assert events[3]["request_bytes"] == 5
    assert batches[0]["service_name"] == "django-svc"


def test_django_async_view(django_app):
    from django.test import AsyncClient

    from reqly.integrations import django as reqly_django

    batches = django_app

    async def run():
        response = await AsyncClient().get("/v2/items/blue-shirt")
        return response.status_code

    assert asyncio.run(run()) == 200
    events = shipped_events(reqly_django._client, batches)
    assert summary(events) == [("GET", "/v2/items/{item_id}", 200, False)]
    assert events[0]["response_bytes"] == 10


def test_django_consumer_and_llm_usage(django_app):
    import hashlib
    import hmac

    from django.conf import settings
    from django.test import Client

    from reqly.integrations import django as reqly_django

    batches = django_app
    settings.REQLY = {**settings.REQLY, "consumer_header": "X-API-Key", "consumer_salt": "s3cret"}
    Client().post("/v2/orders", HTTP_X_API_KEY="key_1")
    [event] = shipped_events(reqly_django._client, batches)
    assert event["consumer_id"] == hmac.new(b"s3cret", b"key_1", hashlib.sha256).hexdigest()[:16]
    assert (event["llm_model"], event["llm_input_tokens"], event["llm_output_tokens"]) == ("gpt-4o", 7, 3)


@pytest.mark.parametrize("route, expected", [
    ("users/<int:pk>/", "/users/{pk}/"),
    ("users/<pk>/orders/<uuid:order_id>", "/users/{pk}/orders/{order_id}"),
    ("^api/users/(?P<pk>[^/.]+)/$", "/api/users/{pk}/"),
    ("^api/users/(?P<pk>[^/.]+)\\.(?P<format>[a-z0-9]+)/?$", "/api/users/{pk}.{format}/?"),
    ("", "/"),
])
def test_normalize_django_route(route, expected):
    pytest.importorskip("django")
    from reqly.integrations.django import normalize_django_route

    assert normalize_django_route(route) == expected


def test_django_push_openapi_takes_the_spec_from_settings(django_app):
    from django.conf import settings

    from reqly.integrations import django as reqly_django

    spec = {"openapi": "3.0.0", "info": {"title": "d", "version": "1"}, "paths": {}}
    settings.REQLY = {**settings.REQLY, "push_openapi": spec}
    reqly_django._client = None
    client = reqly_django._get_client()
    assert client._openapi_pusher is not None
    assert client._openapi_pusher._spec_factory() == spec
