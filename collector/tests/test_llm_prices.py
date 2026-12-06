from datetime import datetime, timezone

import pytest

from app.alerts import notifier
from app.llm import prices as prices_module
from app.llm.prices import Price, PriceTable, price_table
from app.llm.usage import summarize

TABLE = PriceTable({"gpt-4o": Price(2.5, 10), "gpt-4o-mini": Price(0.15, 0.6), "claude-sonnet-4": Price(3, 15)}, "2025-10")


@pytest.mark.parametrize("model, key", [
    ("gpt-4o", "gpt-4o"),
    ("gpt-4o-2024-08-06", "gpt-4o"),  # dated snapshot
    ("GPT-4o-mini-2024-07-18", "gpt-4o-mini"),  # its own key, any case
    ("openai/gpt-4o-mini", "gpt-4o-mini"),  # provider prefix
    ("claude-sonnet-4-20250514", "claude-sonnet-4"),
    ("anthropic.claude-sonnet-4-20250514-v1:0", "claude-sonnet-4"),  # Bedrock id
    ("us.anthropic.claude-sonnet-4-20250514-v1:0", "claude-sonnet-4"),
    ("gpt-4o-latest", "gpt-4o"),
])
def test_lookup_matches_snapshots(model, key):
    assert TABLE.lookup(model)[0] == key


@pytest.mark.parametrize("model", [
    "llama-3.3-70b", "", None, "my-gpt-4o",
    "gpt-4o-audio-preview-x",  # a different model that starts like a key
    "claude-sonnet-4-5",       # not a claude-sonnet-4 snapshot
    "gpt-4o.1",
])
def test_unknown_models_are_unpriced(model):
    assert TABLE.lookup(model) is None


@pytest.mark.parametrize("model, key", [
    ("gpt-5.4-mini", "gpt-5.4-mini"),
    ("gpt-5-2025-08-07", "gpt-5"),
    ("gpt-4o-2024-05-13", "gpt-4o-2024-05-13"),  # the pricier first gpt-4o snapshot
    ("claude-opus-4-5-20251101", "claude-opus-4-5"),
    ("claude-opus-4-1-20250805", "claude-opus-4-1"),
    ("claude-sonnet-5-5", "claude-sonnet-5-5"),
    ("anthropic.claude-opus-5-5", "claude-opus-5-5"),
    ("gemini-2.5-flash-lite", "gemini-2.5-flash-lite"),
    ("gemini-2.5-flash-preview-09-2025", "gemini-2.5-flash"),
    ("openai/gpt-oss-120b", "gpt-oss-120b"),
])
def test_default_table_prices_current_model_ids(model, key):
    price_table.cache_clear()
    assert price_table().lookup(model)[0] == key


@pytest.mark.parametrize("model", ["gpt-5.7", "gpt-5-chat-latest", "claude-sonnet-6", "gemini-4-pro"])
def test_default_table_does_not_guess_new_models(model):
    price_table.cache_clear()
    assert price_table().lookup(model) is None


def test_cost_per_million_tokens():
    assert Price(2.5, 10).cost(1_000_000, 100_000) == pytest.approx(3.5)


def test_default_table_loads_and_can_be_overridden(tmp_path, monkeypatch):
    price_table.cache_clear()
    default = price_table()
    assert default.lookup("gpt-4o-mini")[1] == Price(0.15, 0.6) and default.as_of

    override = tmp_path / "prices.yaml"
    override.write_text("as_of: '2026-10'\nmodels:\n  gpt-4o-mini: {input: 0.1, output: 0.5}\n  in-house-7b: {input: 0, output: 0}\n  broken: {input: x}\n")
    monkeypatch.setenv("LLM_PRICES_FILE", str(override))
    price_table.cache_clear()
    try:
        table = price_table()
        assert table.lookup("gpt-4o-mini")[1] == Price(0.1, 0.5)  # overridden
        assert table.lookup("in-house-7b")[1] == Price(0, 0)  # added
        assert table.lookup("gpt-4o")[1] == Price(2.5, 10)  # kept
        assert table.lookup("broken") is None and table.as_of == "2026-10"
    finally:
        monkeypatch.delenv("LLM_PRICES_FILE")
        price_table.cache_clear()
    assert prices_module.DEFAULT_PRICES.exists()


def test_summarize_costs_per_route():
    day = datetime(2026, 10, 9, tzinfo=timezone.utc)
    rows = [
        {"route": "/chat", "llm_model": "gpt-4o", "requests": 100, "input_tokens": 200_000, "output_tokens": 50_000},
        {"route": "/chat", "llm_model": "gpt-4o-mini", "requests": 300, "input_tokens": 600_000, "output_tokens": 100_000},
        {"route": "/chat", "llm_model": None, "requests": 600, "input_tokens": 0, "output_tokens": 0},
        {"route": "/search", "llm_model": "local-llama", "requests": 50, "input_tokens": 10_000, "output_tokens": 1_000},
        {"route": "/health", "llm_model": None, "requests": 999, "input_tokens": 0, "output_tokens": 0},
    ]
    daily = [{"day": day, "llm_model": "gpt-4o", "input_tokens": 200_000, "output_tokens": 50_000}]
    out = summarize(rows, daily, TABLE)

    chat = out["routes"][0]
    assert chat["route"] == "/chat" and chat["requests"] == 1000 and chat["llm_requests"] == 400
    assert chat["cost_usd"] == pytest.approx((0.5 + 0.5) + (0.09 + 0.06))  # gpt-4o + gpt-4o-mini
    assert [m["model"] for m in chat["models"]] == ["gpt-4o", "gpt-4o-mini"]
    assert chat["cost_per_1k_requests"] == pytest.approx(1000 * chat["cost_usd"] / 1000)
    search = out["routes"][1]
    assert search["route"] == "/search" and search["cost_usd"] == 0 and search["models"][0]["cost_usd"] is None
    assert [r["route"] for r in out["routes"]] == ["/chat", "/search"]  # no LLM: not listed
    assert out["unpriced_models"] == [{"model": "local-llama", "tokens": 11_000}]
    assert out["totals"]["requests"] == 2049 and out["totals"]["llm_requests"] == 450
    assert out["daily"] == [{"day": day, "cost_usd": pytest.approx(1.0)}]
    assert out["prices_as_of"] == "2025-10"


def test_alert_text_names_affected_consumers():
    details = {
        "day_of_week": "Friday", "hour_range": "15:00-16:00", "z_score": 5.1,
        "observed_error_rate": 0.3, "baseline_error_rate": 0.02, "observed_p95_ms": 900, "baseline_p95_ms": 300,
        "affected_consumers": {"active": 12, "affected": 4, "top": [
            {"consumer_id": "a1b2", "requests": 90, "errors": 40}, {"consumer_id": "c3d4", "requests": 20, "errors": 5},
        ]},
    }
    text = notifier.format_text(notifier.OPENED, "shop", "/orders", details)
    assert "• 4 of 12 consumers got errors — most: `a1b2` (40), `c3d4` (5)" in text


GEMINI = Price(0.75, 3.75, changes=((datetime(2027, 1, 1).date(), 1.5, 7.5),))


def test_a_dated_price_change_applies_from_its_day_on():
    assert GEMINI.at(datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)) == Price(0.75, 3.75)
    assert GEMINI.at(datetime(2027, 1, 1, tzinfo=timezone.utc)) == Price(1.5, 7.5)
    assert GEMINI.at(datetime(2027, 1, 1).date()) == Price(1.5, 7.5)
    assert Price(2.5, 10).at(None) == Price(2.5, 10)  # no changes: itself


def test_usage_on_both_sides_of_a_price_change_is_costed_at_each_day_s_price():
    table = PriceTable({"gemini-3.8-flash": GEMINI})
    before, after = datetime(2026, 12, 31, tzinfo=timezone.utc), datetime(2027, 1, 1, tzinfo=timezone.utc)
    rows = [
        {"route": "/chat", "llm_model": "gemini-3.8-flash", "day": before, "requests": 10,
         "input_tokens": 1_000_000, "output_tokens": 0},
        {"route": "/chat", "llm_model": "gemini-3.8-flash", "day": after, "requests": 10,
         "input_tokens": 1_000_000, "output_tokens": 0},
    ]
    daily = [{"day": d, "llm_model": "gemini-3.8-flash", "input_tokens": 1_000_000, "output_tokens": 0}
             for d in (before, after)]
    out = summarize(rows, daily, table)
    chat = out["routes"][0]
    assert chat["cost_usd"] == pytest.approx(0.75 + 1.5)
    assert chat["models"] == [{"model": "gemini-3.8-flash", "priced_as": "gemini-3.8-flash", "llm_requests": 20,
                               "input_tokens": 2_000_000, "output_tokens": 0, "cost_usd": pytest.approx(2.25)}]
    assert [d["cost_usd"] for d in out["daily"]] == [pytest.approx(0.75), pytest.approx(1.5)]


def test_the_default_table_reads_dated_changes(tmp_path, monkeypatch):
    override = tmp_path / "prices.yaml"
    override.write_text("models:\n  m1: {input: 1, output: 2, from: {2027-01-01: {input: 3, output: 4}}}\n"
                        "  m2: {input: 1, output: 2, from: {not-a-date: {input: 3, output: 4}}}\n")
    monkeypatch.setenv("LLM_PRICES_FILE", str(override))
    price_table.cache_clear()
    try:
        table = price_table()
        assert table.lookup("m1")[1].at(datetime(2027, 6, 1).date()) == Price(3, 4)
        assert table.lookup("m2") is None  # malformed: ignored, never half-read
        assert table.lookup("gemini-3.8-flash")[1].at(datetime(2027, 1, 2).date()) == Price(1.5, 7.5)
        assert table.lookup("claude-fable-5-2")[0] == "claude-fable-5-2"
    finally:
        monkeypatch.delenv("LLM_PRICES_FILE")
        price_table.cache_clear()
