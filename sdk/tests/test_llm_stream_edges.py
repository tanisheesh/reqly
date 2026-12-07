"""Ways of consuming an instrumented stream that the plain for-loop tests
don't cover: next()/anext() straight on the stream, an early stop before
get_final_message(), and a final message whose usage can't be read."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from test_llm_clients import _ANTHROPIC_STREAM, _Create, _http_for, _in_request, _usage

import reqly
from reqly.core import request_context as rc

CHUNKS = [SimpleNamespace(model="gpt-4o", usage=None), SimpleNamespace(model="gpt-4o", usage=_usage(10, 5))]


def test_next_on_a_stream_works_and_counts_it():
    client = SimpleNamespace(chat=SimpleNamespace(completions=_Create(lambda kw: iter(CHUNKS))))
    reqly.instrument_openai(client)

    def call():
        stream = client.chat.completions.create(model="gpt-4o", stream=True)
        assert next(stream) is CHUNKS[0]
        assert next(stream) is CHUNKS[1]
        with pytest.raises(StopIteration):
            next(stream)

    assert _in_request(call)[:3] == ("gpt-4o", 10, 5)


def test_anext_on_an_async_stream_works_and_counts_it():
    async def chunks():
        for chunk in CHUNKS:
            yield chunk

    class Completions:
        async def create(self, **kwargs):
            return chunks()

    client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    reqly.instrument_openai(client)

    async def call():
        token = rc.begin_request()
        stream = await client.chat.completions.create(model="gpt-4o", stream=True)
        assert await anext(stream) is CHUNKS[0]
        assert await anext(stream) is CHUNKS[1]
        with pytest.raises(StopAsyncIteration):
            await anext(stream)
        return rc.end_request(token)

    assert asyncio.run(call())[:3] == ("gpt-4o", 10, 5)


def _live_anthropic():
    """A real anthropic client over a response read incrementally, event by
    event, as from a live API: nothing later is there until it is pulled."""
    anthropic = pytest.importorskip("anthropic")
    http = _http_for(anthropic)

    def events():
        for name, data in _ANTHROPIC_STREAM:
            yield f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()

    transport = http.MockTransport(lambda request: http.Response(
        200, headers={"content-type": "text/event-stream"}, content=events()))
    return reqly.instrument_anthropic(anthropic.Anthropic(
        api_key="k", base_url="http://llm.test", http_client=http.Client(transport=transport)))


@pytest.mark.parametrize("stop", ["break", "close_the_loop"])
def test_a_live_helper_stream_stopped_early_still_counts_the_final_message(stop):
    client = _live_anthropic()

    def call():
        with client.messages.stream(model="claude-opus-4-7", max_tokens=10,
                                    messages=[{"role": "user", "content": "hi"}]) as stream:
            if stop == "break":
                for _ in stream:
                    break
            else:
                events = iter(stream)
                next(events)  # message_start only: 1 output token so far
                events.close()  # ends this loop, as on the provider's own stream: not the response
            assert stream.get_final_message().usage.output_tokens == 340

    assert _in_request(call)[:3] == ("claude-opus-4-7", 1200, 340)


class _ClosableStream:
    def __init__(self, chunks):
        self._chunks = iter(chunks)
        self.closed = False

    def __iter__(self):
        return self._chunks

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.mark.parametrize("stop", ["close", "with_block"])
def test_a_stream_left_early_counts_what_it_saw_before_the_request_ends(stop):
    chunks = [SimpleNamespace(model="gpt-4o", usage=_usage(10, 5)), SimpleNamespace(model="gpt-4o", usage=None)]
    raw = _ClosableStream(chunks)
    client = SimpleNamespace(chat=SimpleNamespace(completions=_Create(lambda kw: raw)))
    reqly.instrument_openai(client)
    kept = []

    def call():
        stream = client.chat.completions.create(model="gpt-4o", stream=True)
        kept.append(stream)  # still referenced after the request: no garbage collection to rely on
        if stop == "close":
            for _ in stream:
                break
            stream.close()
        else:
            with stream:
                for _ in stream:
                    break

    assert _in_request(call)[:3] == ("gpt-4o", 10, 5)
    assert raw.closed


def test_closing_one_loop_leaves_the_stream_open():
    raw = _ClosableStream(CHUNKS)
    client = SimpleNamespace(chat=SimpleNamespace(completions=_Create(lambda kw: raw)))
    reqly.instrument_openai(client)

    def call():
        stream = client.chat.completions.create(model="gpt-4o", stream=True)
        loop = iter(stream)
        assert loop is not stream and next(loop) is CHUNKS[0]
        loop.close()
        assert not raw.closed and next(stream) is CHUNKS[1]  # the shared iterator goes on
        assert list(stream) == []  # and ends: the usage is counted

    assert _in_request(call)[:3] == ("gpt-4o", 10, 5)


def test_an_unreadable_final_usage_never_reaches_the_caller():
    final = SimpleNamespace(model="m", usage=SimpleNamespace(input_tokens="invalid", output_tokens=1))

    class Manager:
        def __enter__(self):
            return SimpleNamespace(get_final_message=lambda: final)

        def __exit__(self, *exc):
            return False

    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: None, stream=lambda **kw: Manager()))
    reqly.instrument_anthropic(client)

    def call():
        with client.messages.stream(model="m") as stream:
            assert stream.get_final_message() is final

    _in_request(call)  # no exception
