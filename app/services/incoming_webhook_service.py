"""Administrator lifecycle for one-channel, write-only integrations."""
import secrets
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import Chat, ChatMember, ChatType
from app.models.incoming_webhook import IncomingWebhook
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.services.admin_audit import audit
from app.services.bot_service import BotService, token_digest

TOKEN_PREFIX = "msng_hook_"


def delivery_id(hook_id: int, event_id: str) -> UUID:
    # Namespace is distinct across hooks and event IDs; retry pairs remain
    # stable across restarts without storing provider identifiers or payloads.
    return uuid5(NAMESPACE_URL, f"messenger:incoming:{hook_id}:{event_id}")


class IncomingWebhookService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.bots = BotService(db)

    @staticmethod
    def render(hook: IncomingWebhook, chat_name: str | None) -> dict:
        status = "revoked" if hook.revoked_at else "expired" if hook.expires_at <= datetime.now(timezone.utc) else "active"
        return {"id":hook.id, "name":hook.name, "chat_id":hook.chat_id, "chat_name":chat_name,
                "prefix":hook.prefix, "created_at":hook.created_at, "expires_at":hook.expires_at,
                "revoked_at":hook.revoked_at, "status":status}

    async def choices(self, bot_id: int, cursor: int | None, limit: int, q: str) -> dict:
        await self.bots.require_bot(bot_id)
        stmt = select(Chat.id, Chat.name).join(ChatMember, ChatMember.chat_id == Chat.id).where(
            ChatMember.user_id == bot_id, Chat.type == ChatType.group, Chat.archived.is_(False),
        )
        if q:
            stmt = stmt.where(Chat.name.icontains(q, autoescape=True))
        if cursor is not None:
            stmt = stmt.where(Chat.id < cursor)
        rows = (await self.db.execute(stmt.order_by(Chat.id.desc()).limit(limit+1))).all()
        return {"chats":[{"id":row.id,"name":row.name} for row in rows[:limit]],
                "next_cursor":rows[limit-1].id if len(rows)>limit else None}

    async def list_hooks(self, bot_id: int, cursor: int | None, limit: int) -> dict:
        await self.bots.require_bot(bot_id)
        stmt = select(IncomingWebhook, Chat.name).join(Chat, Chat.id == IncomingWebhook.chat_id).where(IncomingWebhook.bot_id == bot_id)
        if cursor is not None:
            stmt = stmt.where(IncomingWebhook.id < cursor)
        rows = (await self.db.execute(stmt.order_by(IncomingWebhook.id.desc()).limit(limit+1))).all()
        return {"webhooks":[self.render(hook,name) for hook,name in rows[:limit]],
                "next_cursor":rows[limit-1][0].id if len(rows)>limit else None}

    async def issue(self, bot_id: int, chat_id: int, name: str, ttl_days: int, actor_id: int) -> dict:
        # Match chat/member and account-activation lock ordering: chat first,
        # then bot. The membership FK prevents revival on remove/re-add.
        chat = await ChatRepo(self.db).lock(chat_id)
        bot = await self.bots.require_bot(bot_id, lock=True)
        if not chat or chat.type != ChatType.group or not await MemberRepo(self.db).get_single_member(chat_id, bot_id):
            raise HTTPException(404, "Eligible bot conversation not found")
        if not bot.is_active or chat.archived:
            raise HTTPException(409, "Bot or conversation is inactive")
        now = datetime.now(timezone.utc)
        active = await self.db.scalar(select(func.count(IncomingWebhook.id)).where(
            IncomingWebhook.bot_id == bot_id, IncomingWebhook.revoked_at.is_(None), IncomingWebhook.expires_at > now,
        ))
        if active >= 20:
            raise HTTPException(409, "Revoke a webhook before issuing another")
        secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
        hook = IncomingWebhook(chat_id=chat_id, bot_id=bot_id, name=name.strip(),
                               token_hash=token_digest(secret), prefix=secret[:18],
                               expires_at=now+timedelta(days=ttl_days))
        self.db.add(hook)
        await self.db.flush()
        audit(self.db, actor_id, "incoming.issue", hook.id, bot_id=bot_id, ttl_hours=ttl_days * 24)
        await self.db.commit()
        return {**self.render(hook,chat.name), "token":secret}

    async def revoke(self, bot_id: int, hook_id: int, actor_id: int) -> None:
        await self.bots.require_bot(bot_id, lock=True)
        hook = await self.db.scalar(select(IncomingWebhook).where(
            IncomingWebhook.bot_id == bot_id, IncomingWebhook.id == hook_id,
        ).with_for_update())
        if hook is None:
            raise HTTPException(404,"Webhook not found")
        if hook.revoked_at is None:
            hook.revoked_at = datetime.now(timezone.utc)
            audit(self.db, actor_id, "incoming.revoke", hook_id, bot_id=bot_id)
        await self.db.commit()
