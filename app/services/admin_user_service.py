"""Account activation is administrative access control, not account deletion."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.server_roles import is_primary_admin, is_server_admin
from app.core.redis_client import get_redis
from app.models.channel import Channel
from app.models.bot_token import BotToken
from app.models.incoming_webhook import IncomingWebhook
from app.models.outgoing_webhook import OutgoingWebhook
from app.models.chat import ChatMember
from app.models.user import User
from app.repositories.chat.delivery_repo import DeliveryRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.contact_repo import ContactRepository
from app.repositories.recovery_code_repo import RecoveryCodeRepository
from app.services.admin_audit import audit
from app.services.token_service import advance_account_session_epoch, revoke_all
from app.services.password_recovery_store import PasswordRecoveryStore
from app.ws.pubsub import publish, publish_to_many


class AdminUserService:
    def __init__(self,db: AsyncSession):
        self.db = db

    @staticmethod
    def render(user: User) -> dict:
        return {
            "id":user.id,"username":user.username,"is_admin":is_server_admin(user),"is_primary_admin":is_primary_admin(user),
            "is_active":user.is_active,"deactivated_at":user.deactivated_at,
        }

    async def list(self,q: str,filter_by: str,cursor: int | None,limit: int) -> dict:
        stmt = select(User.id,User.username,User.is_active,User.deactivated_at,User.is_admin).where(User.is_bot.is_(False))
        if q:
            stmt = stmt.where(User.username.icontains(q,autoescape=True))
        if filter_by != "all":
            stmt = stmt.where(User.is_active.is_(filter_by == "active"))
        if cursor is not None:
            stmt = stmt.where(User.id < cursor)
        rows = (await self.db.execute(stmt.order_by(User.id.desc()).limit(limit+1))).all()
        return {"users":[self.render(user) for user in rows[:limit]],"next_cursor":rows[limit-1].id if len(rows)>limit else None}

    async def set_active(self,user_id: int,active: bool,actor_id: int) -> dict:
        # Same lock order as account deletion: all affected conversations in
        # ascending order, then the user. Membership and role changes cannot
        # leave the organization with an inaccessible sole administrator.
        delivery = DeliveryRepo(self.db)
        locked = await delivery.account_chat_ids(user_id,lock=True)
        user = await self.db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
        if user is None:
            raise HTTPException(404,"User not found")
        if not active and is_primary_admin(user):
            raise HTTPException(403,"Cannot deactivate the server administrator")
        if not active and user.is_admin:
            raise HTTPException(409,"Demote administrator before deactivating the account")
        if user.is_active == active:
            return self.render(user)
        if not (await delivery.account_chat_ids(user_id)) <= locked:
            raise HTTPException(409,"Membership changed; retry")
        if not active:
            if await self.db.scalar(select(Channel.chat_id).where(Channel.owner_id == user_id).limit(1)) is not None:
                raise HTTPException(409,"Transfer channel ownership before deactivating the account")
            if await MemberRepo(self.db).last_admin_group(user_id) is not None:
                raise HTTPException(409,"Appoint another active group administrator before deactivating the account")
        if user.is_bot:
            audit(self.db, actor_id, "bot.activate" if active else "bot.deactivate", user_id)
        else:
            audit(self.db, actor_id, "user.activate" if active else "user.deactivate", user_id)
            await self.db.flush()
            await RecoveryCodeRepository(self.db).clear(user_id)
            await PasswordRecoveryStore(get_redis()).invalidate(user_id)
        user.is_active = active
        if not user.is_bot:
            advance_account_session_epoch(user)
        user.deactivated_at = None if active else datetime.now(timezone.utc)
        await self.db.flush()
        if not active:
            # Login takes a shared user lock. Revoking the generation under
            # our exclusive lock invalidates existing sockets and tokens,
            # without a gap in which a new login can acquire a session.
            if user.is_bot:
                for model in (BotToken, IncomingWebhook, OutgoingWebhook):
                    await self.db.execute(update(model).where(model.bot_id == user_id, model.revoked_at.is_(None)).values(revoked_at=user.deactivated_at))
            else:
                await revoke_all(get_redis(),user_id)
        own = select(ChatMember.chat_id).where(ChatMember.user_id == user_id)
        recipients = set(await self.db.scalars(select(ChatMember.user_id).where(ChatMember.chat_id.in_(own)).distinct()))
        recipients.update(await ContactRepository(self.db).mutual_ids(user_id))
        await self.db.commit()
        await publish_to_many(list(recipients),{"type":"profile_updated","user_id":user_id})
        return self.render(user)

    async def revoke_sessions(self,user_id: int,admin: User) -> None:
        if user_id == admin.id:
            raise HTTPException(403,"Use your own session settings")
        # Serializes against login and promotion/deactivation using the user lock.
        target = await self.db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
        if target is None:
            raise HTTPException(404,"User not found")
        if target.is_bot:
            raise HTTPException(409, "Manage bot API tokens instead")
        if is_server_admin(target) and not is_primary_admin(admin):
            raise HTTPException(403,"Only the primary administrator can revoke another administrator's sessions")
        audit(self.db, admin.id, "user.revoke_sessions", user_id)
        advance_account_session_epoch(target)
        await self.db.flush()
        await PasswordRecoveryStore(get_redis()).invalidate(user_id)
        await revoke_all(get_redis(),user_id)
        await self.db.commit()

    async def set_role(self,user_id: int,role: str,actor_id: int) -> dict:
        user = await self.db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
        if user is None:
            raise HTTPException(404,"User not found")
        if is_primary_admin(user):
            raise HTTPException(403,"Cannot change the primary administrator role")
        if user.is_bot:
            raise HTTPException(409, "Bot roles cannot be changed")
        desired = role == "admin"
        if desired and not user.is_active:
            raise HTTPException(409,"Cannot promote an inactive account")
        if user.is_admin != desired:
            audit(self.db, actor_id, "user.promote" if desired else "user.demote", user_id)
            user.is_admin = desired
            user.auth_epoch += 1
            await self.db.flush()
            await RecoveryCodeRepository(self.db).clear(user_id)
            await PasswordRecoveryStore(get_redis()).invalidate(user_id)
            await self.db.commit()
            # The target's own devices reload their privileges; no session
            # revocation is needed because every admin API checks the DB role.
            await publish(user_id,{"type":"account_role_updated","user_id":user_id})
        return self.render(user)
