"""The collector's caps on one event (collector/app/event_limits.py).

The collector rejects an event over any cap, and a whole batch whose
service name is too long. The SDK trims to the caps instead, so an odd
value (a long route, a client's made-up Content-Length, a model with no
name) costs a little detail, never the request.
"""

from __future__ import annotations

import math

MAX_SERVICE_NAME_LEN = 128
MAX_ROUTE_LEN = 512
MAX_METHOD_LEN = 16
MAX_SHORT_TEXT_LEN = 255  # error_type, host, llm_model
MAX_RELEASE_LEN = 128
MAX_ENVIRONMENT_LEN = 32
MAX_CONSUMER_ID_LEN = 128
MAX_DURATION_MS = 3_600_000  # collectors before 0.16 take up to 300 000
MAX_BYTES = 10 * 1024**3
MAX_TOKENS = 10_000_000
MAX_MODELS_PER_REQUEST = 16
UNKNOWN_MODEL = "unknown"


def clip(value: str | None, limit: int) -> str | None:
    return value[:limit] if value is not None else None


def duration(ms: float) -> float:
    """Clamped to 0..MAX_DURATION_MS; a NaN becomes 0."""
    if not ms > 0:  # also NaN
        return 0.0
    return min(ms, MAX_DURATION_MS)


def byte_count(value: int | None) -> int | None:
    """None when absent or implausible (negative, or over 10 GiB)."""
    if value is None or not 0 <= value <= MAX_BYTES:
        return None
    return value


def tokens(value: float | None) -> int | None:
    """Whole, non-negative, at most MAX_TOKENS; None when not a finite number."""
    if isinstance(value, int):  # before isfinite(), which can't take an int past a float's range
        return min(max(value, 0), MAX_TOKENS)
    if value is None or not math.isfinite(value):
        return None
    return min(max(int(value), 0), MAX_TOKENS)


def llm_usage(by_model) -> list[dict] | None:
    """llm_usage entries from ((model, input, output), ...), largest first.
    The collector checks the sum of all models, so each model gets at most
    what is left of MAX_TOKENS."""
    left_in = left_out = MAX_TOKENS
    entries = []
    for model, tokens_in, tokens_out in by_model:
        tokens_in, tokens_out = min(tokens(tokens_in) or 0, left_in), min(tokens(tokens_out) or 0, left_out)
        left_in, left_out = left_in - tokens_in, left_out - tokens_out
        entries.append({"model": model, "input_tokens": tokens_in, "output_tokens": tokens_out})
    return entries or None


def is_http_status(code: int) -> bool:
    return 100 <= code <= 599


def model_name(model: object) -> str:
    return str(model)[:MAX_SHORT_TEXT_LEN] or UNKNOWN_MODEL
