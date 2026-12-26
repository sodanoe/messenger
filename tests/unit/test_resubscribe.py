"""Simulate an in-place Pub/Sub reconnect without interrupting the Redis server."""
import asyncio
from unittest.mock import AsyncMock, Mock

import pytest


def test_resubscribe_requests_a_client_refresh(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core import redis_client
    from app.ws.manager import manager
    from app.ws.pubsub import start_listener

    redis = Mock()
    stream = AsyncMock()
    redis.pubsub.return_value = stream
    stream.get_message.side_effect = [
        {"type": "subscribe"},
        None,
        {"type": "subscribe"},
        asyncio.CancelledError(),
    ]
    monkeypatch.setattr(redis_client, "get_redis", lambda: redis)
    monkeypatch.setattr(manager, "send_to_many", AsyncMock())
    ready = asyncio.Event()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(start_listener(ready))
    assert ready.is_set()
    manager.send_to_many.assert_awaited_once_with([], {"type": "resync_required"})


def test_reconnect_backoff_is_bounded_and_resets_only_on_ack(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core import redis_client
    from app.ws.manager import manager
    from app.ws import pubsub

    # A successful subscribe() call without its acknowledgment must not reset
    # retry backoff. Failed streams still release the pool connection.
    failed = [AsyncMock() for _ in range(5)]
    for stream in failed:
        stream.get_message.side_effect = pubsub.aioredis.ConnectionError("synthetic disconnect")
    recovered = AsyncMock()
    recovered.get_message.side_effect = [
        {"type": "subscribe"}, pubsub.aioredis.ConnectionError("synthetic disconnect"),
    ]
    final = AsyncMock()
    final.get_message.side_effect = [{"type": "subscribe"}, asyncio.CancelledError()]
    streams = [*failed, recovered, final]
    redis = Mock()
    redis.pubsub.side_effect = streams
    sequence = []

    def jitter(lower, upper):
        sequence.append((lower, upper))
        return upper

    sleep = AsyncMock()
    monkeypatch.setattr(redis_client, "get_redis", lambda: redis)
    monkeypatch.setattr(pubsub.random, "uniform", jitter)
    monkeypatch.setattr(pubsub.asyncio, "sleep", sleep)
    monkeypatch.setattr(manager, "resync", AsyncMock())
    ready = asyncio.Event()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(pubsub.start_listener(ready))
    assert ready.is_set()
    assert sequence == [(1, 1.25), (2, 2.25), (4, 4.25), (5, 5), (5, 5), (1, 1.25)]
    assert [call.args[0] for call in sleep.await_args_list] == [1.25, 2.25, 4.25, 5, 5, 1.25]
    manager.resync.assert_awaited_once_with()
    for stream in streams:
        stream.aclose.assert_awaited_once_with()
        stream.unsubscribe.assert_not_awaited()


def test_reconnect_cancel_during_backoff_releases_subscription(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core import redis_client
    from app.ws import pubsub

    redis = Mock()
    stream = AsyncMock()
    stream.subscribe.side_effect = pubsub.aioredis.ConnectionError("synthetic connect failure")
    redis.pubsub.return_value = stream
    monkeypatch.setattr(redis_client, "get_redis", lambda: redis)
    sleep = AsyncMock(side_effect=asyncio.CancelledError())
    monkeypatch.setattr(pubsub.asyncio, "sleep", sleep)
    ready = asyncio.Event()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(pubsub.start_listener(ready))
    assert not ready.is_set()
    stream.aclose.assert_awaited_once_with()
    stream.unsubscribe.assert_not_awaited()
    redis.pubsub.assert_called_once_with()
    sleep.assert_awaited_once()
    assert 1 <= sleep.await_args.args[0] <= 1.25
