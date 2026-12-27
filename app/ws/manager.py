"""
WebSocket Connection Manager.

thread-safe, coroutine-safe менеджер WebSocket соединений.
Использует изолированные In-Memory очереди для каждого сокета для предотвращения потерь.
"""

import asyncio
from collections import Counter
import logging
from typing import Dict, Set

from fastapi import WebSocket
from starlette.websockets import WebSocketState

from app.ws.factor_gate import Decision, FactorEpochBatcher
from app.schemas.rich import RICH_FORMAT
from app.services.rich_budget import MAX_PENDING_RICH_FRAMES

logger = logging.getLogger(__name__)

# Bound frames awaiting sealed authorization; dependency batches separately
# cap Redis/PG concurrent reads, leaving headroom for HTTP and presence.
_SEND_SESSION_CHECK_CONCURRENCY = 32
_SEND_SESSION_CHECK_TIMEOUT = 3.0
# The sealed batcher has independent Redis and PG dependency deadlines.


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
        # Charge a conservative <=512 KiB maximum frame for each rich
        # message including visible projection and bounded mention metadata.
        # Count queued AND in-flight frames (8 = <=4 MiB charged per socket).
        self.rich_pending = 0
        self.rich_capacity = asyncio.Event()
        self.rich_capacity.set()

        # Фоновый writer-task
        self.task: asyncio.Task = asyncio.create_task(self._worker())

    @staticmethod
    def is_rich(payload: dict) -> bool:
        return payload.get("content_format") == RICH_FORMAT

    def enqueue(self, payload: dict) -> None:
        rich = self.is_rich(payload)
        if rich and self.rich_pending >= MAX_PENDING_RICH_FRAMES:
            raise asyncio.QueueFull
        self.queue.put_nowait(payload)
        if rich:
            self.rich_pending += 1
            if self.rich_pending >= MAX_PENDING_RICH_FRAMES:
                self.rich_capacity.clear()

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
                    if self.is_rich(payload):
                        self.rich_pending -= 1
                        self.rich_capacity.set()
                    self.queue.task_done()

        except asyncio.CancelledError:
            pass

    def close(self) -> None:
        """Остановка фонового таска."""
        self.rich_capacity.set()
        if not self.task.done() and self.task is not asyncio.current_task():
            self.task.cancel()


class ConnectionManager:
    def __init__(self) -> None:
        # Теперь храним Set из SocketWrapper вместо сырых сокетов WebSocket
        self._connections: Dict[int, Set[SocketWrapper]] = {}
        self._lock = asyncio.Lock()
        self._session_checks = asyncio.BoundedSemaphore(_SEND_SESSION_CHECK_CONCURRENCY)
        self._factor_gate = FactorEpochBatcher()
        self.factor_gate_counts: Counter[str] = Counter()

    async def session_can_send(self, user_id: int, ws: WebSocket) -> bool:
        """Authorize this socket immediately before egress, never cache success."""
        self.factor_gate_counts["checks"] += 1
        sid = getattr(ws.state, "sid", None)
        if not sid:
            self.factor_gate_counts["missing_sid"] += 1
            return False
        try:
            # Bound waiting and execution. Do not hold the manager lock,
            # database rows, or block the Pub/Sub listener during socket IO.
            async with asyncio.timeout(_SEND_SESSION_CHECK_TIMEOUT):
                async with self._session_checks:
                    # Each writer joins only a future sealed operation;
                    # exact Redis SID authority is read first, durable PG
                    # factor authority second. Legacy tickets mean epoch 0.
                    decision = await self._factor_gate.check(
                        user_id, sid, getattr(ws.state, "factor_epoch", 0),
                    )
                    self.factor_gate_counts[decision.value] += 1
                    return decision is Decision.ALLOWED
        except TimeoutError:
            self.factor_gate_counts["timeout"] += 1
            return False
        except asyncio.CancelledError:
            self.factor_gate_counts["cancelled"] += 1
            raise
        except Exception:
            # Unavailable authorization must not disclose queued data. Aggregate
            # counts only; no per-frame logs, credentials or account IDs.
            self.factor_gate_counts["unavailable"] += 1
            return False

    def start_factor_gate(self) -> None:
        if self._factor_gate.closed:
            self._factor_gate = FactorEpochBatcher()
            self.factor_gate_counts.clear()

    async def close_factor_gate(self) -> None:
        await self._factor_gate.close()

    def log_factor_gate_totals(self) -> None:
        totals = self.factor_gate_counts | self._factor_gate.stats
        # This opt-in single shutdown line is visible with Uvicorn's normal
        # log config, which does not enable INFO on arbitrary app modules.
        logging.getLogger("uvicorn.error").info("WS durable factor gate aggregate: %s", dict(sorted(totals.items())))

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
                wrapper.enqueue(payload)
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
                w.enqueue(payload)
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

    async def send_replay(self, user_id: int, payload: dict) -> bool:
        """Pace offline replay only; never block live Pub/Sub on socket IO."""
        if SocketWrapper.is_rich(payload):
            async with self._lock:
                blocked = [w for w in self._connections.get(user_id, ()) if not w.rich_capacity.is_set()]
            if blocked:
                try:
                    async with asyncio.timeout(3):
                        await asyncio.gather(*(w.rich_capacity.wait() for w in blocked))
                except TimeoutError:
                    # An unresponsive socket cannot retain unbounded replay.
                    # Normal disconnect/reconnect uses durable /changes.
                    for wrapper in blocked:
                        if not wrapper.rich_capacity.is_set():
                            await self.disconnect(user_id, wrapper.ws)
        return await self.send_to(user_id, payload)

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
