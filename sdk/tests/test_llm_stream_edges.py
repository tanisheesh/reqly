"""Ways of consuming an instrumented stream that the plain for-loop tests
don't cover: next()/anext() straight on the stream, an early stop before
get_final_message(), and a final message whose usage can't be read."""

import asyncio
from types import SimpleNamespace

import pytest

import reqly
from reqly.core import request_context as rc
from tests.test_llm_clients import _ANTHROPIC_STREAM, _Create, _http_for, _in_request, _sse, _usage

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


def test_a_helper_stream_stopped_early_still_counts_the_final_message():
    anthropic = pytest.importorskip("anthropic")
    http = _http_for(anthropic)
    client = reqly.instrument_anthropic(anthropic.Anthropic(
        api_key="k", base_url="http://llm.test", http_client=http.Client(transport=_sse(http, _ANTHROPIC_STREAM)),
    ))

    def call():
        with client.messages.stream(model="claude-opus-4-7", max_tokens=10,
                                    messages=[{"role": "user", "content": "hi"}]) as stream:
            events = iter(stream)
            next(events)  # message_start only: 1 output token so far
            events.close()
            assert stream.get_final_message().usage.output_tokens == 340

    assert _in_request(call)[:3] == ("claude-opus-4-7", 1200, 340)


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
