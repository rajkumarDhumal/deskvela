import asyncio

import psutil
import pytest
from fake_ollama import MODEL, FakeOllama

from app.config import LocalSettings
from app.local.provider import LoadingBlocked, LowMemory
from app.providers.base import ChatMessage, ChatRequest, Completed, ProviderError, TextDelta

REQUEST = ChatRequest(MODEL, [ChatMessage("user", "hi")])


async def collect(provider):
    return [event async for event in provider.stream_chat(REQUEST)]


async def test_streams_text_and_reports_speed():
    fake = FakeOllama()
    events = await collect(fake.provider)
    assert events[:2] == [TextDelta("Hel"), TextDelta("lo")]
    assert events[2] == Completed("stop", 5, 20, 10.0)


async def test_load_and_chat_use_the_same_options_so_the_model_is_not_loaded_twice():
    fake = FakeOllama()
    fake.settings = LocalSettings(context_length=16384, gpu_layers=12)
    await collect(fake.provider)
    (_, load), (_, chat) = fake.requests
    assert load["options"] == chat["options"] == {"num_ctx": 16384, "num_gpu": 12}
    assert load["keep_alive"] == chat["keep_alive"] == "10m"
    assert chat["think"] is False


async def test_nothing_starts_while_loading_is_turned_off():
    fake = FakeOllama()
    fake.settings = LocalSettings(allow_loading=False)
    with pytest.raises(LoadingBlocked):
        await collect(fake.provider)
    with pytest.raises(LoadingBlocked):
        await fake.provider.load(force=True)
    assert fake.server.starts == 0


def test_only_the_text_variant_is_offered():
    fake = FakeOllama()
    fake.server.installed = lambda: {"a:4b": 9, "a-text:4b": 5, "b:1b": 3}
    assert [m["name"] for m in fake.provider.installed()] == ["a-text:4b", "b:1b"]


async def test_low_memory_is_refused_unless_forced(monkeypatch):
    fake = FakeOllama()
    memory = psutil.virtual_memory()._replace(available=100 * 2**20)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: memory)
    with pytest.raises(LowMemory, match="free RAM"):
        await fake.provider.load()
    assert fake.server.starts == 0
    await fake.provider.load(force=True)
    assert (await fake.provider.status())["state"] == "loaded"


async def test_unload_during_a_reply_stops_it_and_does_not_start_again():
    fake = FakeOllama(hang=True)
    reply = asyncio.create_task(collect(fake.provider))
    while len(fake.requests) < 2:  # noqa: ASYNC110 - polling a fake
        await asyncio.sleep(0.01)
    await fake.provider.unload()
    with pytest.raises(ProviderError, match="unloaded"):
        await reply
    assert not fake.server.running
    assert fake.server.starts == 1


async def test_unload_while_loading_wins():
    fake = FakeOllama()
    original = fake.server.start

    async def slow_start(settings):
        await original(settings)
        await fake.provider.unload()

    fake.server.start = slow_start
    with pytest.raises(ProviderError, match="unloaded"):
        await fake.provider.load()
    assert not fake.server.running
    assert fake.requests == []


@pytest.mark.parametrize("tail", [{"error": "out of memory"}, {"message": {}, "done": False}])
async def test_a_broken_stream_is_an_error_not_a_finished_reply(tail):
    with pytest.raises(ProviderError):
        await collect(FakeOllama(tail=tail).provider)
