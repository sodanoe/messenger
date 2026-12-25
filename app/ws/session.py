"""Жизненный цикл одного WS-соединения: connect → heartbeat-loop → cleanup."""

import asyncio
from collections import deque
from datetime import datetime, timezone
import logging
import time
import uuid

from fastapi import WebSocket, WebSocketDisconnect

from app.core.database import AsyncSessionLocal
from app.repositories.contact_repo import ContactRepository
from app.services.presence import online_ids, record_last_activity
from app.services.token_service import session_active
from app.ws.manager import manager
from app.ws.notifier import ChatNotifier
from app.ws.pubsub import drain_inbox

logger = logging.getLogger(__name__)

HEARTBEAT_TIMEOUT = 35.0
PRESENCE_TTL = 45
CONTACTS_REFRESH_SECONDS = 15
ACTIVITY_PERSIST_SECONDS = 60


async def get_accepted_contact_ids(user_id: int) -> list[int]:
    """Все accepted-контакты юзера. Открывает свою сессию — вызывается из
    долгоживущего WS-соединения, вне обычного per-request db: Depends.
    """
    async with AsyncSessionLocal() as db:
        repo = ContactRepository(db)
        return await repo.mutual_ids(user_id)


class WsSession:
    """Один WS-сеанс. Аутентификация (тикет) уже пройдена снаружи —
    сюда приходит готовый user_id.
    """

    def __init__(self, user_id: int, ws: WebSocket, redis) -> None:
        self.user_id = user_id
        self.ws = ws
        self.redis = redis
        self.notifier = ChatNotifier()
        self.contact_ids: list[int] = []
        self.last_refresh = time.monotonic()
        self.socket_id = uuid.uuid4().hex
        self.last_active_at = None
        self.last_activity_write = 0.0

    async def _presence(self, leave=False):
        key = f"ws:online:{self.user_id}"
        now = int(time.time())
        pipe = self.redis.pipeline()
        pipe.zremrangebyscore(key, "-inf", now)
        if leave:
            pipe.zrem(key, self.socket_id)
        else:
            pipe.zadd(key, {self.socket_id: now + PRESENCE_TTL})
            pipe.expire(key, PRESENCE_TTL)
        pipe.zcard(key)
        return (await pipe.execute())[-1]

    # ── lifecycle ────────────────────────────────────────────────────

    async def connect(self) -> None:
        """Регистрация сокета, presence, дренаж inbox, online-уведомления."""
        self.contact_ids = await get_accepted_contact_ids(self.user_id)

        await manager.connect(self.user_id, self.ws)
        if not await session_active(self.redis, self.user_id, self.ws.state.sid):
            raise WebSocketDisconnect()
        count = await self._presence()
        await self._record_activity(force=True)

        await drain_inbox(self.user_id)
        if count == 1:
            await self.notifier.user_online(self.contact_ids, self.user_id)
        await self._send_online_contacts()

        logger.info("WS open  user_id=%s  contacts=%s", self.user_id, self.contact_ids)

    async def run(self) -> None:
        """Receive-loop: ждём пинги от клиента, обновляем presence,
        периодически диффим список контактов.
        """
        recent = deque()
        while True:
            try:
                message = await asyncio.wait_for(
                    self.ws.receive(), timeout=HEARTBEAT_TIMEOUT
                )
            except asyncio.TimeoutError:
                logger.info("WS heartbeat timeout user_id=%s", self.user_id)
                return
            except WebSocketDisconnect:
                self._mark_disconnected()
                logger.info("WS client disconnected user_id=%s", self.user_id)
                return

            if message["type"] == "websocket.disconnect":
                self._mark_disconnected()
                logger.info("WS client disconnected user_id=%s", self.user_id)
                return

            if message["type"] == "websocket.receive":
                now = time.monotonic()
                while recent and recent[0] <= now - 2:
                    recent.popleft()
                if message.get("text") not in {"ping", "ping:sync"} or len(recent) >= 8:
                    await self.ws.close(code=1008)
                    return
                recent.append(now)
                await self._on_heartbeat()
                if message.get("text") == "ping:sync":
                    await manager.send_socket(self.user_id, self.ws, {"type": "pong"})

    async def cleanup(self) -> None:
        """Снять сокет из менеджера; если это было последнее устройство
        юзера — погасить presence и уведомить контакты об offline.
        """
        await manager.disconnect(self.user_id, self.ws)

        # Persist the observed disconnect before removing the last lease.
        # Otherwise a concurrent API read can observe offline alongside an
        # older persisted timestamp while cleanup is still in progress.
        if self.last_active_at is not None:
            await record_last_activity(self.user_id, self.last_active_at)
        remaining = await self._presence(leave=True)
        if remaining == 0:
            await self.notifier.user_offline(
                await get_accepted_contact_ids(self.user_id), self.user_id
            )

        logger.info("WS cleaned user_id=%s", self.user_id)

    # ── internals ────────────────────────────────────────────────────

    async def _send_online_contacts(self, *, sync=False) -> None:
        online = sorted(await online_ids(self.redis, self.contact_ids))
        if sync or online:
            await manager.send_socket(
                self.user_id, self.ws, {"type": "contacts_online", "user_ids": online}
            )

    def _mark_disconnected(self) -> None:
        # A normal socket close is an observed end of presence. On a
        # heartbeat timeout, retain the last successful heartbeat instead.
        if self.last_active_at is not None:
            self.last_active_at = datetime.now(timezone.utc)

    async def _record_activity(self, *, force: bool = False) -> None:
        self.last_active_at = datetime.now(timezone.utc)
        now = time.monotonic()
        if force or now - self.last_activity_write >= ACTIVITY_PERSIST_SECONDS:
            self.last_activity_write = now
            await record_last_activity(self.user_id, self.last_active_at)

    async def _on_heartbeat(self) -> None:
        if not await session_active(self.redis, self.user_id, self.ws.state.sid):
            raise WebSocketDisconnect()
        await self._presence()
        await self._record_activity()
        if time.monotonic() - self.last_refresh >= CONTACTS_REFRESH_SECONDS:
            self.last_refresh = time.monotonic()
            await self._refresh_contacts()
            await self._send_online_contacts(sync=True)

    async def _refresh_contacts(self) -> None:
        new_contact_ids = await get_accepted_contact_ids(self.user_id)
        new_set, old_set = set(new_contact_ids), set(self.contact_ids)
        if new_set == old_set:
            return

        # Кого добавили — уведомляем их, что мы ONLINE
        added = list(new_set - old_set)
        if added:
            await self.notifier.user_online(added, self.user_id)

        # Кого удалили — уведомляем их, что мы для них OFFLINE
        removed = list(old_set - new_set)
        if removed:
            await self.notifier.user_offline(removed, self.user_id)

        logger.info(
            "WS contacts changed user_id=%s old=%s new=%s",
            self.user_id,
            len(self.contact_ids),
            len(new_contact_ids),
        )
        self.contact_ids = new_contact_ids
