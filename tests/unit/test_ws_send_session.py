"""Session authorization is enforced at WS egress, not only on receipt."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from starlette.websockets import WebSocketState


def test_egress_rechecks_every_queued_event_and_preserves_sibling(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core import redis_client
    from app.services import token_service
    from app.ws.manager import ConnectionManager

    async def exercise():
        manager = ConnectionManager()
        allowed = {"one", "two"}
        calls = []
        redis = object()
        monkeypatch.setattr(redis_client, "get_redis", lambda: redis)

        async def active(client, pairs):
            assert client is redis
            assert all(uid == 17 for uid, _ in pairs)
            calls.extend(sid for _, sid in pairs)
            return {(uid, sid) for uid, sid in pairs if sid in allowed}

        monkeypatch.setattr(token_service, "active_egress_sessions", active)
        monkeypatch.setattr(token_service, "active_factor_epochs", AsyncMock(side_effect=lambda ids: {uid: 0 for uid in ids}))
        first_started, release = asyncio.Event(), asyncio.Event()
        first_messages, sibling_messages = [], []

        async def first_send(message):
            first_messages.append(message)
            first_started.set()
            await release.wait()

        async def sibling_send(message):
            sibling_messages.append(message)

        def socket(sid, send):
            return SimpleNamespace(state=SimpleNamespace(sid=sid),
                                   client_state=WebSocketState.CONNECTED,
                                   accept=AsyncMock(), send_json=AsyncMock(side_effect=send),
                                   close=AsyncMock())

        first, sibling = socket("one", first_send), socket("two", sibling_send)
        try:
            await manager.connect(17, first)
            await manager.connect(17, sibling)
            first_wrapper = next(w for w in manager._connections[17] if w.ws is first)
            second_wrapper = next(w for w in manager._connections[17] if w.ws is sibling)
            await manager.send_to(17, {"type": "first"})
            await asyncio.wait_for(first_started.wait(), 1)
            await manager.send_to(17, {"type": "queued"})
            allowed.remove("one")
            release.set()
            await asyncio.wait_for(first_wrapper.task, 1)
            await asyncio.wait_for(second_wrapper.queue.join(), 1)
            assert first_messages == [{"type": "first"}]
            first.close.assert_awaited_once()
            await manager.resync()
            await asyncio.wait_for(second_wrapper.queue.join(), 1)
            assert sibling_messages == [{"type": "first"}, {"type": "queued"}, {"type": "resync_required"}]
            assert calls.count("one") == 2 and calls.count("two") == 3
            sibling.close.assert_not_awaited()
        finally:
            release.set()
            await manager.disconnect(17, first)
            await manager.disconnect(17, sibling)

    asyncio.run(exercise())


def test_egress_fails_closed_on_missing_sid_error_and_timeout(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core import redis_client
    from app.services import token_service
    from app.ws import manager as module

    async def exercise():
        monkeypatch.setattr(redis_client, "get_redis", lambda: object())
        monkeypatch.setattr(module, "_SEND_SESSION_CHECK_TIMEOUT", .03)
        manager = module.ConnectionManager()
        for sid, reason in ((None, "missing"), ("one", "error"), ("two", "timeout")):
            async def active(*args):
                if reason == "error":
                    raise RuntimeError("synthetic Redis unavailable")
                if reason == "timeout":
                    await asyncio.sleep(10)
                raise AssertionError("missing sid must not query Redis")
            check = AsyncMock(side_effect=active)
            monkeypatch.setattr(token_service, "active_egress_sessions", check)
            ws = SimpleNamespace(state=SimpleNamespace(sid=sid),
                                 client_state=WebSocketState.CONNECTED,
                                 accept=AsyncMock(), send_json=AsyncMock(), close=AsyncMock())
            await manager.connect(17, ws)
            wrapper = next(iter(manager._connections[17]))
            await manager.send_socket(17, ws, {"type": "resync_required"})
            await asyncio.wait_for(wrapper.task, 1)
            ws.send_json.assert_not_awaited()
            ws.close.assert_awaited_once()
            assert not await manager.has_connection(17)
            assert check.await_count == (0 if sid is None else 1)
        await manager.close_factor_gate()

    asyncio.run(exercise())


def test_egress_concurrency_cap_does_not_hold_manager_lock(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/unused")
    monkeypatch.setenv("JWT_SECRET", "unused")
    monkeypatch.setenv("CRYPTO_KEY", "0" * 64)
    from app.core import redis_client
    from app.services import token_service
    from app.ws import manager as module

    async def exercise():
        monkeypatch.setattr(redis_client, "get_redis", lambda: object())
        monkeypatch.setattr(module, "_SEND_SESSION_CHECK_CONCURRENCY", 4)
        manager = module.ConnectionManager()
        gate, entered = asyncio.Event(), asyncio.Event()
        active, peak = 0, 0

        async def check(redis, pairs):
            nonlocal active, peak
            active += len(pairs)
            peak = max(peak, active)
            if active == 4:
                entered.set()
            try:
                await gate.wait()
                return set(pairs)
            finally:
                active -= len(pairs)

        monkeypatch.setattr(token_service, "active_egress_sessions", check)
        monkeypatch.setattr(token_service, "active_factor_epochs", AsyncMock(side_effect=lambda ids: {uid: 0 for uid in ids}))
        sockets = [SimpleNamespace(state=SimpleNamespace(sid=str(uid)),
                                  client_state=WebSocketState.CONNECTED,
                                  accept=AsyncMock(), send_json=AsyncMock(), close=AsyncMock())
                   for uid in range(1,21)]
        try:
            for uid, ws in enumerate(sockets,1):
                await manager.connect(uid, ws)
            await manager.send_to_many(list(range(1,21)), {"type": "resync_required"})
            await asyncio.wait_for(entered.wait(), 1)
            assert peak == 4
            assert await asyncio.wait_for(manager.has_connection(19), .1)
            gate.set()
            await asyncio.wait_for(asyncio.gather(*(w.queue.join() for ws in manager._connections.values()
                                                   for w in ws)), 1)
            assert peak == 4
            for ws in sockets:
                ws.send_json.assert_awaited_once_with({"type": "resync_required"})
                ws.close.assert_not_awaited()
        finally:
            gate.set()
            for uid, ws in enumerate(sockets,1):
                await manager.disconnect(uid, ws)

    asyncio.run(exercise())
