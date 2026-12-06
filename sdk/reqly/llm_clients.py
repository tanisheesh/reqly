"""Token usage from LLM clients without ``record_llm_usage()`` calls::

    client = reqly.instrument_openai(OpenAI())       # or AsyncOpenAI()
    client = reqly.instrument_anthropic(Anthropic())  # or AsyncAnthropic()

Patches that one client object (never the classes): its create methods --
OpenAI chat completions, Responses, completions and embeddings; Anthropic
messages -- and the ``stream()`` helpers (``client.messages.stream(...)``,
``client.chat.completions.stream(...)``, ``client.responses.stream(...)``)
add each call's tokens to the request being served. Streams count when they
finish; OpenAI chat streams only report usage with
``stream_options={"include_usage": True}``. Works with any client shaped
like these (Groq, Mistral, vLLM and LiteLLM's OpenAI-compatible clients).
Never raises into the app: a response it can't read is skipped.
"""

from __future__ import annotations

import functools
import inspect
import logging

from .core.request_context import LLMUsage, current_usage, usage_from_response
from .llm_streams import IN_HELPER, Stream, add_usage, wrap_stream_helper

logger = logging.getLogger("reqly")

_PATCHED = "_reqly_instrumented"

_OPENAI_METHODS = (("chat", "completions"), ("responses",), ("completions",), ("embeddings",))
_ANTHROPIC_METHODS = (("messages",),)

def _observe(result, streaming: bool, usage: LLMUsage | None):
    if streaming:
        return Stream(result, usage)
    try:
        add_usage(usage, usage_from_response(result))
    except Exception:
        logger.debug("reqly: couldn't read an LLM response's usage", exc_info=True)
    return result


def _wrap(create):
    if inspect.iscoroutinefunction(create):
        @functools.wraps(create)
        async def acreate(*args, **kwargs):
            if IN_HELPER.get():
                return await create(*args, **kwargs)
            usage = current_usage()  # the request that made the call
            result = await create(*args, **kwargs)
            return _observe(result, bool(kwargs.get("stream")), usage)

        return acreate

    @functools.wraps(create)
    def screate(*args, **kwargs):
        if IN_HELPER.get():
            return create(*args, **kwargs)
        usage = current_usage()
        result = create(*args, **kwargs)
        if inspect.isawaitable(result):  # an async client whose create isn't a coroutine function
            async def later():
                return _observe(await result, bool(kwargs.get("stream")), usage)

            return later()
        return _observe(result, bool(kwargs.get("stream")), usage)

    return screate


def _instrument(client, paths):
    if client is None or getattr(client, _PATCHED, False):
        return client
    patched = 0
    for path in paths:
        try:
            resource = client
            for name in path:
                resource = getattr(resource, name)
            create = resource.create
        except AttributeError:
            continue  # an older SDK without this API
        resource.create = _wrap(create)
        helper = getattr(resource, "stream", None)
        if callable(helper):
            resource.stream = wrap_stream_helper(helper)
        patched += 1
    if patched == 0:
        logger.warning("reqly: %s has none of the create methods to instrument", type(client).__name__)
        return client
    try:
        setattr(client, _PATCHED, True)
    except AttributeError:
        pass  # a client that refuses new attributes stays unmarked; it is instrumented all the same
    return client


def instrument_openai(client):
    """Count the tokens of every call made with this OpenAI (or OpenAI-
    compatible) client. Returns the client."""
    return _instrument(client, _OPENAI_METHODS)


def instrument_anthropic(client):
    """Count the tokens of every call made with this Anthropic client.
    Returns the client."""
    return _instrument(client, _ANTHROPIC_METHODS)
