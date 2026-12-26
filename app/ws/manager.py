"""
WebSocket Connection Manager.

thread-safe, coroutine-safe менеджер WebSocket соединений.
Использует изолированные In-Memory очереди для каждого сокета для предотвращения потерь.
"""

import asyncio
import logging
from typing import Dict, Set

from fastapi import WebSocket
from starlette.websockets import WebSocketState

logger = logging.getLogger(__name__)

# Leave capacity in the shared Redis pool for HTTP, presence and Pub/Sub.
_SEND_SESSION_CHECK_CONCURRENCY = 32
_SEND_SESSION_CHECK_TIMEOUT = 3.0


class SocketWrapper:
    """Обертка над сокетом с изолированной очередью отправки."""

    def __init__(
        self,
        manager: "ConnectionManager",
        user_id: int,
        ws: WebSocket,
    ) -> None:
        self.manager = manager
        self.user_id = user_id
        self.ws = ws

        # Ограниченная очередь защищает память сервера
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=100)

        # Фоновый writer-task
        self.task: asyncio.Task = asyncio.create_task(self._worker())

    async def _worker(self) -> None:
        try:
            while True:
                payload = await self.queue.get()

                try:
                    if self.ws.client_state != WebSocketState.CONNECTED:
                        break

                    # A queued event or missed Pub/Sub control frame is not an
                    # authorization decision. Recheck the exact session at egress.
                    if not await self.manager.session_can_send(self.user_id, self.ws):
                        await self.manager.disconnect(self.user_id, self.ws)
                        break

                    await self.ws.send_json(payload)

                except Exception as exc:
                    logger.debug(
                        "SocketWrapper worker send error (user_id=%s socket=%s): %s",
                        self.user_id,
                        id(self.ws),
                        exc,
                    )

                    try:
                        await self.manager.disconnect(
                            self.user_id,
                            self.ws,
                        )
                    except Exception:
                        pass

                    break

                finally:
                    self.queue.task_done()

        except asyncio.CancelledError:
            pass

    def close(self) -> None:
        """Остановка фонового таска."""
        if not self.task.done() and self.task is not asyncio.current_task():
            self.task.cancel()


class ConnectionManager:
    def __init__(self) -> None:
        # Теперь храним Set из SocketWrapper вместо сырых сокетов WebSocket
        self._connections: Dict[int, Set[SocketWrapper]] = {}
        self._lock = asyncio.Lock()
        self._session_checks = asyncio.BoundedSemaphore(_SEND_SESSION_CHECK_CONCURRENCY)

    async def session_can_send(self, user_id: int, ws: WebSocket) -> bool:
        """Authorize this socket immediately before egress, never cache success."""
        from app.core.redis_client import get_redis
        from app.services.token_service import session_active

        sid = getattr(ws.state, "sid", None)
        if not sid:
            return False
        try:
            # Bound both waiting for a slot and executing Redis authorization.
            # Do not hold the manager lock or block the Pub/Sub listener.
            async with asyncio.timeout(_SEND_SESSION_CHECK_TIMEOUT):
                async with self._session_checks:
                    return await session_active(get_redis(), user_id, sid)
        except Exception as exc:
            # Unavailable authorization must not disclose queued data. Do not
            # log credentials, payloads, or Redis connection details.
            logger.debug("WS send authorization unavailable: %s", type(exc).__name__)
            return False

    # ── connect / disconnect ──────────────────────────────────────────

    async def connect(self, user_id: int, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            wrapper = SocketWrapper(self, user_id, ws)
            self._connections.setdefault(user_id, set()).add(wrapper)

        logger.debug(
            "WS connected: user_id=%s  sockets=%s  total_users=%s",
            user_id,
            len(self._connections.get(user_id, set())),
            len(self._connections),
        )

    async def disconnect(self, user_id: int, ws: WebSocket) -> None:
        """Безопасное отключение с блокировкой."""
        async with self._lock:
            wrappers = self._connections.get(user_id)
            if not wrappers:
                return

            # Находим нужную обертку по сырому сокету
            target = next((w for w in wrappers if w.ws == ws), None)
            if target:
                target.close()  # Останавливаем воркер
                wrappers.discard(target)

            if not wrappers:
                del self._connections[user_id]

        # Закрываем сокет вне блокировки
        try:
            if ws.client_state != WebSocketState.DISCONNECTED:
                await ws.close()
        except Exception:
            pass

        logger.debug(
            "WS disconnected: user_id=%s  total_users=%s",
            user_id,
            len(self._connections),
        )

    async def revoke(self, user_id: int, sid: str | None, except_sid: str | None = None) -> None:
        async with self._lock:
            sockets = [
                w.ws
                for w in self._connections.get(user_id, ())
                if (sid is None or w.ws.state.sid == sid) and (except_sid is None or w.ws.state.sid != except_sid)
            ]
        for ws in sockets:
            await self.disconnect(user_id, ws)

    # ── presence ─────────────────────────────────────────────────────

    async def has_connection(self, user_id: int) -> bool:
        """Есть ли хотя бы один зарегистрированный сокет у пользователя.

        Используется pubsub-слушателем перед drain_inbox(), чтобы не
        вычищать inbox в Redis, если для пользователя ещё не успел
        зарегистрироваться сокет (race между connect() и приходом
        pub/sub-сигнала).
        """
        async with self._lock:
            wrappers = self._connections.get(user_id)
            return bool(wrappers)

    # ── send helpers ──────────────────────────────────────────────────

    async def send_socket(self, user_id: int, ws: WebSocket, payload: dict) -> None:
        # Heartbeat acknowledgements belong to exactly this connection.
        async with self._lock:
            wrapper = next(
                (w for w in self._connections.get(user_id, ()) if w.ws is ws), None
            )
        if wrapper:
            try:
                wrapper.queue.put_nowait(payload)
            except asyncio.QueueFull:
                await self.disconnect(user_id, ws)

    async def send_to(self, user_id: int, payload: dict) -> bool:
        """
        Отправляет JSON во все сокеты пользователя через очереди.
        Метод мгновенный, он НЕ блокирует вызовы из Redis Pub/Sub Listener.
        """
        async with self._lock:
            wrappers = self._connections.get(user_id, set())
            if not wrappers:
                return False
            wrappers_copy = list(wrappers)

        dead: Set[SocketWrapper] = set()
        sent = False

        for w in wrappers_copy:
            # Если сокет уже мертв на уровне протокола
            if w.ws.client_state != WebSocketState.CONNECTED:
                dead.add(w)
                continue

            try:
                # put_nowait мгновенно кладет сообщение в очередь сокета.
                # Больше никакой uvicorn/fastapi RuntimeError здесь не вылетит.
                w.queue.put_nowait(payload)
                sent = True
            except asyncio.QueueFull:
                # Очередь переполнена (клиент «завис» / backpressure).
                # Удаляем сокет, чтобы не копить мусор в памяти.
                logger.warning(
                    "User %s socket %s queue full. Dropping connection.",
                    user_id,
                    id(w.ws),
                )
                dead.add(w)

        # Очистка мертвых соединений
        for wrapper in dead:
            await self.disconnect(user_id, wrapper.ws)

        return sent

    async def resync(self) -> None:
        """A Pub/Sub gap may have affected any local connection."""
        async with self._lock:
            users = list(self._connections)
        await self.send_to_many(users, {"type": "resync_required"})

    async def send_to_many(self, user_ids: list[int], payload: dict) -> None:
        """Отправка множеству пользователей с изоляцией ошибок."""
        if not user_ids:
            return

        results = await asyncio.gather(
            *(self.send_to(uid, payload) for uid in user_ids),
            return_exceptions=True,
        )

        for uid, result in zip(user_ids, results):
            if isinstance(result, Exception):
                logger.error("send_to_many failed for user_id=%s: %s", uid, result)


manager = ConnectionManager()
