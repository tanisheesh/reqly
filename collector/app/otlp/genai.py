"""LLM calls recorded with the OpenTelemetry GenAI conventions (client spans
with gen_ai.usage.input_tokens / output_tokens), attributed to the HTTP server
span they ran under -- the nearest ancestor in the same export -- the way the
SDKs' record_llm_usage() attributes them to the current request."""

from __future__ import annotations

from ..event_limits import MAX_SHORT_TEXT_LEN, MAX_TOKENS
from ..llm.splits import cap_per_model, summarize_models
from .spans import Resource, Span, first

_MAX_ANCESTRY = 64


def is_http_server(span: Span) -> bool:
    return span.is_server and (
        first(span.attrs, "http.request.method", "http.method") is not None
        or first(span.attrs, "http.response.status_code", "http.status_code") is not None
    )


def _genai_usage(attrs: dict) -> tuple[str, int, int] | None:
    """(model, input tokens, output tokens) of a GenAI span, or None."""
    tokens_in = first(attrs, "gen_ai.usage.input_tokens", "gen_ai.usage.prompt_tokens")
    tokens_out = first(attrs, "gen_ai.usage.output_tokens", "gen_ai.usage.completion_tokens")
    if tokens_in is None and tokens_out is None:
        return None
    model = first(attrs, "gen_ai.response.model", "gen_ai.request.model")
    if model is None:
        return None
    try:
        tokens_in, tokens_out = int(tokens_in or 0), int(tokens_out or 0)
    except (TypeError, ValueError, OverflowError):  # OverflowError: an infinite double
        return None
    if not (0 <= tokens_in <= MAX_TOKENS and 0 <= tokens_out <= MAX_TOKENS):
        return None
    return str(model)[:MAX_SHORT_TEXT_LEN], tokens_in, tokens_out


def llm_usage_by_server_span(resources: list[Resource]) -> dict[tuple[str, str], dict]:
    """GenAI usage summed onto the HTTP server span each LLM call ran under:
    {(trace, span): {"llm_model", "llm_input_tokens", "llm_output_tokens",
    "per_model"}}. Like the SDKs: the model with the most tokens, all tokens
    summed, and each model's own tokens (for llm_usage_splits)."""
    parents: dict[tuple[str, str], str] = {}
    servers: set[tuple[str, str]] = set()
    calls: list[tuple[tuple[str, str], tuple[str, int, int]]] = []
    for resource in resources:
        for span in resource.spans:
            key = (span.trace_id, span.span_id)
            parents[key] = span.parent_id
            if is_http_server(span):
                servers.add(key)
            usage = _genai_usage(span.attrs)
            if usage is not None:
                calls.append((key, usage))

    per_server: dict[tuple[str, str], dict[str, list[int]]] = {}
    for key, (model, tokens_in, tokens_out) in calls:
        node, steps = key, 0
        while node not in servers and steps < _MAX_ANCESTRY:
            parent = parents.get(node)
            if not parent:
                break
            node, steps = (node[0], parent), steps + 1
        if node not in servers:
            continue  # its request isn't in this export (or there is none)
        totals = per_server.setdefault(node, {}).setdefault(model, [0, 0])
        totals[0] += tokens_in
        totals[1] += tokens_out

    out = {}
    for server, models in per_server.items():
        top, _, _, per_model = summarize_models([(m, t[0], t[1]) for m, t in models.items()])
        per_model = cap_per_model(per_model, MAX_TOKENS)  # many calls can sum past the cap
        out[server] = {
            "llm_model": top,
            "llm_input_tokens": sum(m[1] for m in per_model),
            "llm_output_tokens": sum(m[2] for m in per_model),
            "per_model": per_model,
        }
    return out
