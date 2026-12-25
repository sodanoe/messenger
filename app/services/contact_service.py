import logging

from fastapi import HTTPException, status
from redis.exceptions import RedisError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_client import get_redis
from app.models.contact import Contact, ContactStatus
from app.models.user import User
from app.repositories.avatar_repo import UserAvatarRepo
from app.repositories.contact_repo import ContactRepository
from app.repositories.user_repo import UserRepository
from app.services.presence import online_ids
from app.ws.notifier import ChatNotifier


class ContactService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.contacts = ContactRepository(db)
        self.users = UserRepository(db)

    async def _refresh_pair(self, me: int, other: int, *, removed=False) -> None:
        try:
            active = set()
            if not removed and other in await self.contacts.mutual_ids(me):
                active = await online_ids(get_redis(), [me, other])
            notifier = ChatNotifier()
            # This private event updates the acting user’s other devices only.
            await notifier.contact_updated(me, other)
            for uid, peer in [(me, other), (other, me)]:
                send = notifier.user_online if uid in active else notifier.user_offline
                await send([peer], uid)
        except RedisError:
            logging.getLogger(__name__).exception(
                "Presence refresh failed after contact update"
            )

    async def list_contacts(self, me: int, redis) -> list[dict]:
        rows = await self.contacts.list_for_user(me)
        if not rows:
            return []

        contact_ids = [c.contact_user_id for c in rows]
        users = {u.id: u for u in await self.users.get_by_ids(contact_ids)}

        # Batch presence check — один pipeline вместо N запросов
        avatars = await UserAvatarRepo(self.db).latest_paths(contact_ids)
        active = await online_ids(redis, await self.contacts.mutual_ids(me))

        result = []
        for c in rows:
            user = users.get(c.contact_user_id)
            result.append(
                {
                    "id": c.id,
                    "contact_user_id": c.contact_user_id,
                    "avatar_url": avatars.get(c.contact_user_id),
                    "username": user.username if user else None,
                    "status": c.status,
                    "has_unread": c.has_unread,
                    "is_online": c.contact_user_id in active,
                    "last_message": None,
                }
            )

        return result

    async def list_blocked_users(self, me: int) -> list[dict]:
        rows = await self.db.execute(
            select(User.id, User.username)
            .join(Contact, Contact.contact_user_id == User.id)
            .where(Contact.user_id == me, Contact.status == ContactStatus.blocked)
            .order_by(User.username, User.id)
        )
        return [{"user_id": row.id, "username": row.username} for row in rows]

    async def add_contact(self, me: int, username: str) -> dict:
        target = await self.users.get_by_username(username)
        if not target:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
            )
        if target.id == me:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot add yourself"
            )

        await self.contacts.lock_pair(me, target.id)
        existing = await self.contacts.get(me, target.id)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Already a contact"
            )

        c1, _ = await self.contacts.create_pair(me, target.id)
        await self.db.commit()
        await self._refresh_pair(me, target.id)
        return {"id": c1.id, "contact_user_id": target.id, "username": target.username}

    async def delete_contact(self, me: int, contact_user_id: int) -> None:
        await self.contacts.lock_pair(me, contact_user_id)
        existing = await self.contacts.get(me, contact_user_id)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found"
            )
        reverse = await self.contacts.get(contact_user_id, me)
        if reverse and reverse.status == ContactStatus.blocked:
            raise HTTPException(403, "Contact unavailable")
        await self.contacts.delete_pair(me, contact_user_id)
        await self.db.commit()
        await self._refresh_pair(me, contact_user_id, removed=True)

    async def block_contact(self, me: int, contact_user_id: int) -> None:
        await self.contacts.lock_pair(me, contact_user_id)
        existing = await self.contacts.get(me, contact_user_id)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found"
            )
        await self.contacts.block(me, contact_user_id)
        await self.db.commit()
        await self._refresh_pair(me, contact_user_id, removed=True)

    async def unblock_contact(self, me: int, contact_user_id: int) -> None:
        await self.contacts.lock_pair(me, contact_user_id)
        contact = await self.contacts.get(me, contact_user_id)
        if not contact:
            raise HTTPException(404, "Contact not found")
        if contact.status == ContactStatus.blocked:
            contact.status = ContactStatus.accepted
        await self.db.commit()
        await self._refresh_pair(me, contact_user_id)

    async def search_users(self, me: int, q: str) -> list[dict]:
        # Один запрос вместо двух: ищем все заблокированные связи
        # в обе стороны через OR
        blocked_res = await self.db.execute(
            select(
                Contact.contact_user_id,
                Contact.user_id,
            ).where(
                Contact.status == ContactStatus.blocked,
                or_(
                    Contact.user_id == me,
                    Contact.contact_user_id == me,
                ),
            )
        )
        blocked_ids: set[int] = set()
        for row in blocked_res.all():
            # Добавляем того, кто не является нами
            blocked_ids.add(row.contact_user_id if row.user_id == me else row.user_id)

        result = await self.db.execute(
            select(User)
            .where(
                User.username.icontains(q, autoescape=True),
                User.id != me,
                User.id.not_in(blocked_ids),
            )
            .order_by(User.username)
            .limit(50)
        )
        users = result.scalars().all()
        paths = await UserAvatarRepo(self.db).latest_paths([u.id for u in users])
        return [
            {"id": u.id, "username": u.username, "avatar_url": paths.get(u.id)}
            for u in users
            if u.id not in blocked_ids
        ]
