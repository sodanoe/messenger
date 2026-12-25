"""Account activation is administrative access control, not account deletion."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis_client import get_redis
from app.models.channel import Channel
from app.models.chat import ChatMember
from app.models.user import User
from app.repositories.chat.delivery_repo import DeliveryRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.contact_repo import ContactRepository
from app.services.token_service import revoke_all
from app.ws.pubsub import publish_to_many


class AdminUserService:
    def __init__(self,db: AsyncSession):
        self.db = db

    @staticmethod
    def render(user: User) -> dict:
        return {
            "id":user.id,"username":user.username,"is_admin":user.username == settings.ADMIN_USERNAME,
            "is_active":user.is_active,"deactivated_at":user.deactivated_at,
        }

    async def list(self,q: str,filter_by: str,cursor: int | None,limit: int) -> dict:
        stmt = select(User.id,User.username,User.is_active,User.deactivated_at)
        if q:
            stmt = stmt.where(User.username.icontains(q,autoescape=True))
        if filter_by != "all":
            stmt = stmt.where(User.is_active.is_(filter_by == "active"))
        if cursor is not None:
            stmt = stmt.where(User.id < cursor)
        rows = (await self.db.execute(stmt.order_by(User.id.desc()).limit(limit+1))).all()
        return {"users":[self.render(user) for user in rows[:limit]],"next_cursor":rows[limit-1].id if len(rows)>limit else None}

    async def set_active(self,user_id: int,active: bool) -> dict:
        # Same lock order as account deletion: all affected conversations in
        # ascending order, then the user. Membership and role changes cannot
        # leave the organization with an inaccessible sole administrator.
        delivery = DeliveryRepo(self.db)
        locked = await delivery.account_chat_ids(user_id,lock=True)
        user = await self.db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
        if user is None:
            raise HTTPException(404,"User not found")
        if not active and user.username == settings.ADMIN_USERNAME:
            raise HTTPException(403,"Cannot deactivate the server administrator")
        if user.is_active == active:
            return self.render(user)
        if not (await delivery.account_chat_ids(user_id)) <= locked:
            raise HTTPException(409,"Membership changed; retry")
        if not active:
            if await self.db.scalar(select(Channel.chat_id).where(Channel.owner_id == user_id).limit(1)) is not None:
                raise HTTPException(409,"Transfer channel ownership before deactivating the account")
            if await MemberRepo(self.db).last_admin_group(user_id) is not None:
                raise HTTPException(409,"Appoint another active group administrator before deactivating the account")
        user.is_active = active
        user.deactivated_at = None if active else datetime.now(timezone.utc)
        await self.db.flush()
        if not active:
            # Login takes a shared user lock. Revoking the generation under
            # our exclusive lock invalidates existing sockets and tokens,
            # without a gap in which a new login can acquire a session.
            await revoke_all(get_redis(),user_id)
        own = select(ChatMember.chat_id).where(ChatMember.user_id == user_id)
        recipients = set(await self.db.scalars(select(ChatMember.user_id).where(ChatMember.chat_id.in_(own)).distinct()))
        recipients.update(await ContactRepository(self.db).mutual_ids(user_id))
        await self.db.commit()
        await publish_to_many(list(recipients),{"type":"profile_updated","user_id":user_id})
        return self.render(user)

    async def revoke_sessions(self,user_id: int,admin_id: int) -> None:
        if user_id == admin_id:
            raise HTTPException(403,"Use your own session settings")
        # Serializes against login using the existing user-row lock.
        if await self.db.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
            raise HTTPException(404,"User not found")
        await revoke_all(get_redis(),user_id)
        await self.db.commit()
