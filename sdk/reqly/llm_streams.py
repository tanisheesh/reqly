"""Streamed LLM responses: wrappers that count a stream's tokens when it
finishes, however it is consumed, and never raise into the app."""

from __future__ import annotations

import contextvars
import functools
import inspect
import logging
from collections.abc import AsyncIterator, Iterator

from .core.request_context import LLMUsage, _as_count, _field, current_usage, usage_from_response

logger = logging.getLogger("reqly")

# Snapshots the stream helpers keep of the whole response, usage included,
# however the stream was consumed (iterated, text_stream, until_done()).
_SNAPSHOTS = ("current_message_snapshot", "current_completion_snapshot")
_FINAL_METHODS = ("get_final_message", "get_final_completion", "get_final_response")
# Set while a stream() helper opens its stream: OpenAI's chat helper calls the
# (instrumented) create() itself, and the helper already counts that call.
IN_HELPER: contextvars.ContextVar[bool] = contextvars.ContextVar("reqly_llm_in_helper", default=False)


def add_usage(usage: LLMUsage | None, found) -> None:
    if usage is not None and found is not None:
        model, tokens_in, tokens_out = found
        usage.add(model, tokens_in, tokens_out)


class _StreamTally:
    """Usage seen in a stream's chunks: OpenAI's final chunk (with
    include_usage), Responses' response.completed, Anthropic's message_start
    / message_delta."""

    def __init__(self) -> None:
        self.model: str | None = None
        self.input_tokens = 0
        self.output_tokens = 0
        self.seen = False

    def observe(self, chunk) -> None:
        kind = _field(chunk, "type")
        if kind == "message_start":  # Anthropic
            message = _field(chunk, "message")
            self.model = _field(message, "model") or self.model
            usage = _field(message, "usage")
            self.input_tokens = _as_count(_field(usage, "input_tokens"))
            self.output_tokens = _as_count(_field(usage, "output_tokens"))
            self.seen = True
        elif kind == "message_delta":  # Anthropic: output so far, cumulative
            output = _field(_field(chunk, "usage"), "output_tokens")
            if output is not None:
                self.output_tokens = _as_count(output)
                self.seen = True
        elif kind == "response.completed":  # OpenAI Responses
            self._take(usage_from_response(_field(chunk, "response")))
        elif kind == "chunk" and _field(chunk, "chunk") is not None:  # OpenAI chat stream helper
            self.observe(_field(chunk, "chunk"))
        elif _field(chunk, "usage") is not None:  # OpenAI chat, include_usage
            self._take(usage_from_response(chunk))
        if self.model is None and _field(chunk, "model"):
            self.model = str(_field(chunk, "model"))

    def _take(self, found) -> None:
        if found is not None:
            self.model, self.input_tokens, self.output_tokens = found
            self.seen = True

    def result(self):
        return (self.model or "unknown", self.input_tokens, self.output_tokens) if self.seen else None


class Stream:
    """Passes a stream through unchanged, adding its usage once it ends."""

    def __init__(self, stream, usage: LLMUsage | None) -> None:
        self._stream = stream
        self._usage = usage
        self._tally = _StreamTally()
        self._done = False
        self._sync: Iterator | None = None
        self._async: AsyncIterator | None = None

    def _finish(self) -> None:
        if not self._done:
            self._done = True
            try:
                add_usage(self._usage, self._tally.result())
            except Exception:
                logger.debug("reqly: couldn't read a stream's usage", exc_info=True)

    def _observe(self, chunk) -> None:
        try:
            self._tally.observe(chunk)
        except Exception:
            logger.debug("reqly: couldn't read a stream chunk", exc_info=True)

    def _ended(self) -> None:
        """Consumption stopped (finished, failed or abandoned)."""
        self._finish()

    # Iteration as the providers' own streams do it (openai's and anthropic's
    # Stream): next() / anext() and every for loop share one iterator, and
    # __iter__ is a generator over it, so iter(stream).close() ends that loop
    # only, not the response. Kept exactly, so instrumenting changes nothing
    # for the app. The shared generator's finally counts the usage when the
    # stream ends or fails; close() and leaving a with block count what was
    # seen if it stops early. (Special methods aren't looked up through
    # __getattr__, so they live here.)
    def _chunks(self):
        try:
            for chunk in self._stream:
                self._observe(chunk)
                yield chunk
        finally:
            self._ended()

    async def _achunks(self):
        try:
            async for chunk in self._stream:
                self._observe(chunk)
                yield chunk
        finally:
            self._ended()

    def _shared(self) -> Iterator:
        if self._sync is None:
            self._sync = self._chunks()
        return self._sync

    def _ashared(self) -> AsyncIterator:
        if self._async is None:
            self._async = self._achunks()
        return self._async

    def __iter__(self):
        for chunk in self._shared():  # not `yield from`: that would close the shared one too
            yield chunk

    def __next__(self):
        return next(self._shared())

    async def __aiter__(self):
        async for chunk in self._ashared():
            yield chunk

    async def __anext__(self):
        return await anext(self._ashared())

    def __enter__(self):
        self._stream.__enter__()
        return self

    def __exit__(self, *exc):
        try:
            return self._stream.__exit__(*exc)
        finally:
            self._ended()

    async def __aenter__(self):
        await self._stream.__aenter__()
        return self

    async def __aexit__(self, *exc):
        try:
            return await self._stream.__aexit__(*exc)
        finally:
            self._ended()

    def __getattr__(self, name):  # .response, .close(), ...
        attr = getattr(self._stream, name)
        if name != "close" or not callable(attr):
            return attr
        if inspect.iscoroutinefunction(attr):
            async def aclose(*args, **kwargs):
                self._ended()
                return await attr(*args, **kwargs)

            return aclose

        def close(*args, **kwargs):
            self._ended()
            return attr(*args, **kwargs)

        return close


class _HelperStream(Stream):
    """The stream inside a ``with client.messages.stream(...) as s:``
    block. Its usage is taken once, when the block ends: from the helper's
    own snapshot, else from the events seen or a get_final_*() result."""

    def __init__(self, stream, usage: LLMUsage | None) -> None:
        super().__init__(stream, usage)
        self._final: tuple[str, int, int] | None = None

    def _ended(self) -> None:
        """Not yet: iteration can stop early and get_final_*() still drain
        the rest; the manager's exit takes the usage."""

    def _finish(self) -> None:
        if self._done:
            return
        self._done = True
        try:
            found = None
            for name in _SNAPSHOTS:
                try:
                    snapshot = getattr(self._stream, name)
                except Exception:  # no events yet, or not this helper
                    continue
                found = usage_from_response(snapshot)
                if found is not None:
                    break
            add_usage(self._usage, found or self._final or self._tally.result())
        except Exception:
            logger.debug("reqly: couldn't read a stream helper's usage", exc_info=True)

    def _keep_final(self, result) -> None:
        """The final message's usage; never raises into the caller, whose
        call to the provider has already succeeded."""
        try:
            self._final = self._final or usage_from_response(result)
        except Exception:
            logger.debug("reqly: couldn't read a final message's usage", exc_info=True)

    def __getattr__(self, name):
        attr = getattr(self._stream, name)
        if name not in _FINAL_METHODS or not callable(attr):
            return attr
        if inspect.iscoroutinefunction(attr):
            async def final_async(*args, **kwargs):
                result = await attr(*args, **kwargs)
                self._keep_final(result)
                return result

            return final_async

        def final(*args, **kwargs):
            result = attr(*args, **kwargs)
            self._keep_final(result)
            return result

        return final


class _StreamManager:
    """What a ``stream()`` helper returns: a (sync or async) context manager
    yielding the stream. Passed through, with the stream wrapped."""

    def __init__(self, manager, usage: LLMUsage | None) -> None:
        self._manager = manager
        self._usage = usage
        self._stream: _HelperStream | None = None

    def __enter__(self):
        token = IN_HELPER.set(True)
        try:
            self._stream = _HelperStream(self._manager.__enter__(), self._usage)
        finally:
            IN_HELPER.reset(token)
        return self._stream

    def __exit__(self, *exc):
        if self._stream is not None:
            self._stream._finish()  # never raises
        return self._manager.__exit__(*exc)

    async def __aenter__(self):
        token = IN_HELPER.set(True)
        try:
            self._stream = _HelperStream(await self._manager.__aenter__(), self._usage)
        finally:
            IN_HELPER.reset(token)
        return self._stream

    async def __aexit__(self, *exc):
        if self._stream is not None:
            self._stream._finish()
        return await self._manager.__aexit__(*exc)

    def __getattr__(self, name):
        return getattr(self._manager, name)


def wrap_stream_helper(stream):
    @functools.wraps(stream)
    def helper(*args, **kwargs):
        token = IN_HELPER.set(True)
        try:
            manager = stream(*args, **kwargs)
        finally:
            IN_HELPER.reset(token)
        return _StreamManager(manager, current_usage())

    return helper
