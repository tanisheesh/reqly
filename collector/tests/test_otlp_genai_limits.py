"""GenAI span token counts past the collector's limits."""

import math

from app.event_limits import MAX_TOKENS
from app.otlp.genai import _genai_usage
from app.otlp.mapping import map_resource_spans
from tests.test_otlp_mapping import HTTP_OK, SERVER_ID, _child, _events, _span, _tree


def test_tokens_summed_past_the_cap_are_capped_with_their_split():
    calls = [
        _child(f"{i}" * 16, SERVER_ID, {"gen_ai.response.model": model, "gen_ai.usage.input_tokens": 8_000_000})
        for i, model in ((1, "a"), (2, "b"), (3, "c"))
    ]
    result = map_resource_spans(_tree(_span({**HTTP_OK, "http.route": "/chat"}), *calls))
    [event] = _events(result)
    assert event["llm_input_tokens"] == MAX_TOKENS
    main = event["llm_input_tokens"] + sum(s[5] for s in result.llm_splits if s[4] == event["llm_model"])
    assert main >= 0  # the main model never ends up with a negative count
    assert main + sum(s[5] for s in result.llm_splits if s[4] != event["llm_model"]) == MAX_TOKENS


def test_an_infinite_or_missing_token_count_is_no_usage():
    for value in (math.inf, -math.inf, math.nan):
        assert _genai_usage({"gen_ai.response.model": "m", "gen_ai.usage.input_tokens": value}) is None
    assert _genai_usage({"gen_ai.response.model": "m", "gen_ai.usage.input_tokens": 7.0}) == ("m", 7, 0)
