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
