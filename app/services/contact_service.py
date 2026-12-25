import logging

from fastapi import HTTPException, status
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_client import get_redis
from app.models.contact import ContactStatus
from app.models.user import User
from app.repositories.avatar_repo import UserAvatarRepo
from app.repositories.block_repo import BlockRepository
from app.repositories.contact_repo import ContactRepository
from app.repositories.user_repo import UserRepository
from app.services.presence import online_ids
from app.services.user_directory import UserDirectoryService
from app.ws.notifier import ChatNotifier


class ContactService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.contacts = ContactRepository(db)
        self.blocks = BlockRepository(db)
        self.users = UserRepository(db)

    async def refresh_pair(self, me: int, other: int, *, removed=False, presence=True) -> None:
        try:
            active = set()
            if presence and not removed and other in await self.contacts.mutual_ids(me):
                active = await online_ids(get_redis(), [me, other])
            notifier = ChatNotifier()
            # This private event updates the acting user’s other devices only.
            await notifier.contact_updated(me, other)
            if not presence:
                return
            for uid, peer in [(me, other), (other, me)]:
                send = notifier.user_online if uid in active else notifier.user_offline
                await send([peer], uid)
        except RedisError:
            logging.getLogger(__name__).exception(
                "Presence refresh failed after contact update"
            )

    async def authorize_direct_send(self, me: int, other: int | None, *, establish: bool = False) -> bool:
        """Return True only when a first send creates the legacy contact pair.

        The caller owns the message transaction; all changes roll back if
        validation or insertion fails. Legacy sends still require a contact.
        """
        if other is None:
            raise HTTPException(404, "Chat member not found")
        await self.contacts.lock_pair(me, other)
        if await self.users.active_ids([me,other],lock=True) != {me,other}:
            raise HTTPException(403,"Account is inactive")
        if await self.blocks.any_between(me, other):
            raise HTTPException(403, "Contact unavailable")
        contact, reverse = await self.contacts.get_pair(me, other)
        if not contact:
            if establish and reverse is None:
                await self.contacts.create_pair(me, other)
                return True
            raise HTTPException(403, "Not in contacts")
        if contact.status != ContactStatus.accepted:
            raise HTTPException(403, "Contact is blocked")
        if reverse and reverse.status == ContactStatus.blocked:
            raise HTTPException(403, "You are blocked")
        if establish and (not reverse or reverse.status != ContactStatus.accepted):
            raise HTTPException(403, "Contact unavailable")
        return False

    async def list_contacts(self, me: int, redis) -> list[dict]:
        rows = await self.contacts.list_for_user(me)
        if not rows:
            return []

        contact_ids = [c.contact_user_id for c in rows]
        # Batch presence check — один pipeline вместо N запросов
        avatars = await UserAvatarRepo(self.db).latest_paths(contact_ids)
        mutual = set(await self.contacts.mutual_ids(me))
        active = await online_ids(redis, list(mutual))
        # Read the persisted timestamp after the offline observation (WS
        # cleanup persists the final activity before removing its lease).
        users = {u.id: u for u in await self.users.get_by_ids(contact_ids)}

        blocked = await self.blocks.own_ids(me)
        result = []
        for c in rows:
            user = users.get(c.contact_user_id)
            result.append(
                {
                    "id": c.id,
                    "contact_user_id": c.contact_user_id,
                    "avatar_url": avatars.get(c.contact_user_id),
                    "username": user.username if user else None,
                    "status": ContactStatus.blocked if c.contact_user_id in blocked else c.status,
                    "has_unread": c.has_unread,
                    "is_active": bool(user and user.is_active),
                    **({"is_bot": True} if user and user.is_bot else {}),
                    "is_online": bool(user and user.is_active and c.contact_user_id in active),
                    "last_seen_at": user.last_activity_at if user and user.is_active and user.show_last_seen and user.id in mutual and user.id not in active else None,
                    "last_message": None,
                }
            )

        return result

    async def list_blocked_users(self, me: int) -> list[dict]:
        rows = await self.db.execute(
            select(User.id, User.username)
            .where(User.id.in_(self.blocks.owned_ids(me)))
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
        if await self.users.active_ids([me,target.id],lock=True) != {me,target.id}:
            raise HTTPException(404,"User not found")
        existing = await self.contacts.get(me, target.id)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Already a contact"
            )

        if await self.blocks.any_between(me, target.id):
            raise HTTPException(403, "Contact unavailable")
        c1, _ = await self.contacts.create_pair(me, target.id)
        await self.db.commit()
        await self.refresh_pair(me, target.id)
        return {"id": c1.id, "contact_user_id": target.id, "username": target.username}

    async def delete_contact(self, me: int, contact_user_id: int) -> None:
        await self.contacts.lock_pair(me, contact_user_id)
        existing = await self.contacts.get(me, contact_user_id)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found"
            )
        if await self.blocks.has_from(contact_user_id, me):
            raise HTTPException(403, "Contact unavailable")
        # A legacy mark set by an old worker during migration must survive
        # deleting the relationship as a separate privacy edge.
        if existing.status == ContactStatus.blocked:
            await self.blocks.add(me, contact_user_id)
        await self.contacts.delete_pair(me, contact_user_id)
        await self.db.commit()
        await self.refresh_pair(me, contact_user_id, removed=True)

    async def block_user(self, me: int, other: int, *, require_contact: bool = False) -> None:
        if me == other:
            raise HTTPException(400, "Cannot block yourself")
        await self.contacts.lock_pair(me, other)
        contact = await self.contacts.get(me, other)
        if require_contact and not contact:
            raise HTTPException(404, "Contact not found")
        if not await self.users.get_by_id(other):
            raise HTTPException(404, "User not found")
        changed = await self.blocks.add(me, other)
        # Keep legacy accepted pairs fail-closed during rollback or rolling
        # deployment. A pending relationship must not become accepted later.
        if contact and contact.status == ContactStatus.accepted:
            contact.status = ContactStatus.blocked
            changed = True
        if not changed:
            return
        await self.db.commit()
        await self.refresh_pair(me, other, removed=True, presence=contact is not None)

    async def unblock_user(self, me: int, other: int, *, require_contact: bool = False) -> None:
        await self.contacts.lock_pair(me, other)
        contact = await self.contacts.get(me, other)
        if require_contact and not contact:
            raise HTTPException(404, "Contact not found")
        changed = await self.blocks.remove(me, other)
        if contact and contact.status == ContactStatus.blocked:
            contact.status = ContactStatus.accepted
            changed = True
        if not changed:
            return
        await self.db.commit()
        await self.refresh_pair(me, other, presence=contact is not None)

    async def block_contact(self, me: int, contact_user_id: int) -> None:
        await self.block_user(me, contact_user_id, require_contact=True)

    async def unblock_contact(self, me: int, contact_user_id: int) -> None:
        await self.unblock_user(me, contact_user_id, require_contact=True)

    async def search_users(self, me: int, q: str) -> list[dict]:
        return await UserDirectoryService(self.db).search(me, q)
