"""An event over one of the collector's caps is rejected whole, and a service
name over its cap loses the whole batch: the SDK trims instead, so a strange
value costs a little detail, never the request."""

import math

from reqly.core import limits
from reqly.core.capture import build_event
from reqly.core.config import Config
from reqly.core.request_context import LLMUsage


def _event(**over):
    base = dict(service_name="svc", method="GET", route="/x", status_code=200, duration_ms=1.0,
                error=False, error_type=None, sdk_version="t")
    return build_event(**{**base, **over}).to_dict()


def test_long_strings_are_cut_to_the_collector_caps():
    event = _event(service_name="s" * 300, method="X" * 40, route="/" + "a" * 2000,
                   error_type="E" * 400, consumer_id="c" * 300)
    assert len(event["service_name"]) == limits.MAX_SERVICE_NAME_LEN == 128
    assert len(event["method"]) == limits.MAX_METHOD_LEN == 16
    assert len(event["route"]) == limits.MAX_ROUTE_LEN == 512
    assert len(event["error_type"]) == limits.MAX_SHORT_TEXT_LEN == 255
    assert len(event["consumer_id"]) == limits.MAX_CONSUMER_ID_LEN == 128


def test_values_within_the_caps_are_untouched():
    event = _event(method="PATCH", route="/users/{id}", error_type="ValueError", request_bytes=0, response_bytes=10)
    assert (event["method"], event["route"], event["error_type"]) == ("PATCH", "/users/{id}", "ValueError")
    assert (event["request_bytes"], event["response_bytes"]) == (0, 10)


def test_an_empty_route_or_method_still_makes_a_valid_event():
    event = _event(method="", route="")
    assert (event["method"], event["route"]) == ("UNKNOWN", "__unmatched__")


def test_an_implausible_byte_count_is_dropped_not_the_event():
    # Content-Length is the client's to set: a huge or negative one mustn't hide the request.
    event = _event(request_bytes=10**14, response_bytes=-5)
    assert (event["request_bytes"], event["response_bytes"]) == (None, None)


def test_durations_are_clamped_to_what_the_collector_keeps():
    assert _event(duration_ms=2 * 3_600_000.0)["duration_ms"] == limits.MAX_DURATION_MS == 3_600_000
    assert _event(duration_ms=-3.0)["duration_ms"] == 0
    assert _event(duration_ms=math.nan)["duration_ms"] == 0


def test_a_status_outside_http_is_recorded_as_a_server_error():
    for status in (0, 99, 600, 999):
        event = _event(status_code=status)
        assert (event["status_code"], event["error"]) == (500, True), status
        assert event["error_type"] == f"InvalidStatus{status}"
    assert _event(status_code=599)["status_code"] == 599


def test_llm_usage_stays_within_the_caps():
    usage = LLMUsage()
    usage.add("", 5, 5)  # a client that reports no model name
    usage.add("gpt", 20_000_000, 1.5)  # a provider that reports fractions
    event = _event(llm=usage.summary())
    assert event["llm_model"] == "gpt"
    assert event["llm_input_tokens"] == limits.MAX_TOKENS == 10_000_000
    models = {m["model"]: (m["input_tokens"], m["output_tokens"]) for m in event["llm_usage"]}
    # the collector checks the sum: the largest model is counted first, the rest get what is left
    assert models == {"gpt": (10_000_000, 1), "unknown": (0, 5)}


def test_token_counts_that_are_not_finite_numbers_are_dropped():
    assert [limits.tokens(v) for v in (math.inf, math.nan, -4, 2.9)] == [None, None, 0, 2]
    # an int too large for a float is capped, not an OverflowError
    assert limits.tokens(10**400) == limits.MAX_TOKENS and limits.tokens(-(10**400)) == 0


def test_config_cuts_the_service_name_release_and_environment():
    config = Config.resolve(service_name="s" * 300, collector_url=None, api_key=None, sample_rate=None,
                            flush_interval_seconds=None, max_batch_size=None, max_queue_size=None,
                            ignore_routes=None, capture_request_body=None, release="r" * 300,
                            environment="e" * 99)
    assert (len(config.service_name), len(config.release), len(config.environment)) == (128, 128, 32)
