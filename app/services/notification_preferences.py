"""Update only the actor's settings; legacy imports never replace server choices."""
import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatMember
from app.models.user import User
from app.schemas.common import NotificationLevel
from app.ws.pubsub import publish

logger = logging.getLogger(__name__)


class NotificationPreferences:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    async def _refresh(user_id: int, event: dict):
        try:
            await publish(user_id, event)
        except RedisError:
            logger.warning("Notification preference saved, live refresh unavailable")

    async def set_account(self, user_id: int, level: NotificationLevel, if_unset: bool = False) -> dict:
        stmt = update(User).where(User.id == user_id, User.notification_level.is_distinct_from(level))
        if if_unset:
            stmt = stmt.where(User.notification_level.is_(None))
        result = await self.db.execute(stmt.values(notification_level=level).returning(User.notification_level))
        changed = result.scalar_one_or_none()
        if changed is not None:
            await self.db.commit()
            await self._refresh(user_id, {"type": "notification_preferences_updated", "user_id": user_id})
            return {"notification_level": changed}
        row = (await self.db.execute(select(User.notification_level).where(User.id == user_id))).first()
        if row is None:
            raise HTTPException(404, "User not found")
        return {"notification_level": row[0]}

    async def set_temporary_dnd(self, user_id: int, minutes: int) -> dict:
        now = datetime.now(timezone.utc)
        until = now + timedelta(minutes=minutes) if minutes else None
        stmt = update(User).where(User.id == user_id, User.dnd_until.is_distinct_from(until))
        row = (await self.db.execute(stmt.values(dnd_until=until).returning(User.dnd_until))).first()
        if row is not None:
            await self.db.commit()
            await self._refresh(user_id, {"type": "notification_preferences_updated", "user_id": user_id})
            return {"dnd_until": row[0], "dnd_server_time": datetime.now(timezone.utc)}
        row = (await self.db.execute(select(User.dnd_until).where(User.id == user_id))).first()
        if row is None:
            raise HTTPException(404, "User not found")
        return {"dnd_until": row[0], "dnd_server_time": datetime.now(timezone.utc)}

    async def set_chat(self, chat_id: int, user_id: int, muted: bool, if_unset: bool = False) -> dict:
        membership = (ChatMember.chat_id == chat_id, ChatMember.user_id == user_id)
        stmt = update(ChatMember).where(*membership, ChatMember.notifications_muted.is_distinct_from(muted))
        if if_unset:
            stmt = stmt.where(ChatMember.notifications_muted.is_(None))
        result = await self.db.execute(stmt.values(notifications_muted=muted).returning(ChatMember.notifications_muted))
        changed = result.scalar_one_or_none()
        if changed is not None:
            await self.db.commit()
            await self._refresh(user_id, {"type": "chat_notification_updated", "chat_id": chat_id})
            return {"notifications_muted": changed}
        row = (await self.db.execute(select(ChatMember.notifications_muted).where(*membership))).first()
        if row is None:
            raise HTTPException(404, "Chat not found")
        return {"notifications_muted": row[0]}
