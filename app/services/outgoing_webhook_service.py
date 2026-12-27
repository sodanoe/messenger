"""Administrator lifecycle and atomic, bounded enqueue on matching human sends."""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.outgoing_transport import BlockedTarget, parse_target
from app.crypto.service import async_encrypt_text
from app.models.chat import Chat, ChatType
from app.models.outgoing_webhook import OutgoingDelivery, OutgoingWebhook
from app.models.user import User
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.services.admin_audit import audit
from app.services.bot_service import BotService

MAX_ACTIVE = 20
MAX_PENDING = 100


def allowed_hosts() -> frozenset[str]:
    # The settings validator has already canonicalized this exact allowlist.
    return frozenset(filter(None,settings.OUTGOING_WEBHOOK_ALLOWED_HOSTS.split(",")))


def first_token(content: str) -> str:
    words = content.split(maxsplit=1)
    return words[0] if words else ""


class OutgoingWebhookService:
    def __init__(self,db: AsyncSession):
        self.db=db
        self.bots=BotService(db)

    @staticmethod
    def render(hook: OutgoingWebhook, chat_name: str | None) -> dict:
        if hook.revoked_at:
            status="revoked"
        elif hook.expires_at <= datetime.now(timezone.utc):
            status="expired"
        else:
            try:
                parse_target(hook.target_url,allowed_hosts())
                status="active"
            except BlockedTarget:
                status="blocked"
        return {"id":hook.id,"name":hook.name,"chat_id":hook.chat_id,"chat_name":chat_name,
                "target_url":hook.target_url,"trigger":hook.trigger,"created_at":hook.created_at,
                "expires_at":hook.expires_at,"revoked_at":hook.revoked_at,"status":status,
                "last_result":hook.last_result,"last_http_status":hook.last_http_status,
                "last_attempt_at":hook.last_attempt_at,"dropped_count":hook.dropped_count}

    async def list_hooks(self,bot_id: int,cursor: int | None,limit: int) -> dict:
        await self.bots.require_bot(bot_id)
        stmt=select(OutgoingWebhook,Chat.name).join(Chat,Chat.id==OutgoingWebhook.chat_id).where(OutgoingWebhook.bot_id==bot_id)
        if cursor is not None:
            stmt=stmt.where(OutgoingWebhook.id<cursor)
        rows=(await self.db.execute(stmt.order_by(OutgoingWebhook.id.desc()).limit(limit+1))).all()
        return {"allowed_hosts":sorted(allowed_hosts()),"webhooks":[self.render(hook,name) for hook,name in rows[:limit]],
                "next_cursor":rows[limit-1][0].id if len(rows)>limit else None}

    async def issue(self,bot_id: int,chat_id: int,name: str,target_url: str,trigger: str,ttl_days: int,actor_id: int) -> dict:
        hosts=allowed_hosts()
        if not hosts:
            raise HTTPException(409,"Outgoing webhooks are disabled")
        try:
            parse_target(target_url,hosts)
        except BlockedTarget as exc:
            raise HTTPException(422,str(exc)) from None
        chat=await ChatRepo(self.db).lock(chat_id)
        bot=await self.bots.require_bot(bot_id,lock=True)
        if not chat or chat.type!=ChatType.group or not await MemberRepo(self.db).get_single_member(chat_id,bot_id):
            raise HTTPException(404,"Eligible bot conversation not found")
        if not bot.is_active or chat.archived:
            raise HTTPException(409,"Bot or conversation is inactive")
        now=datetime.now(timezone.utc)
        conditions=(OutgoingWebhook.revoked_at.is_(None),OutgoingWebhook.expires_at>now)
        for scope in (OutgoingWebhook.bot_id==bot_id,OutgoingWebhook.chat_id==chat_id):
            active=await self.db.scalar(select(func.count(OutgoingWebhook.id)).where(scope,*conditions))
            if active>=MAX_ACTIVE:
                raise HTTPException(409,"Revoke an outgoing webhook before issuing another")
        secret="msng_sign_"+secrets.token_urlsafe(32)
        hook=OutgoingWebhook(chat_id=chat_id,bot_id=bot_id,name=name.strip(),target_url=target_url,
                             trigger=trigger,secret_encrypted=await async_encrypt_text(secret),
                             expires_at=now+timedelta(days=ttl_days))
        self.db.add(hook)
        await self.db.flush()
        audit(self.db, actor_id, "outgoing.issue", hook.id, bot_id=bot_id, ttl_hours=ttl_days * 24)
        await self.db.commit()
        return {**self.render(hook,chat.name),"token":secret}

    async def revoke(self,bot_id: int,hook_id: int,actor_id: int) -> None:
        await self.bots.require_bot(bot_id,lock=True)
        hook=await self.db.scalar(select(OutgoingWebhook).where(
            OutgoingWebhook.bot_id==bot_id,OutgoingWebhook.id==hook_id,
        ).with_for_update())
        if hook is None:
            raise HTTPException(404,"Outgoing webhook not found")
        if hook.revoked_at is None:
            hook.revoked_at=datetime.now(timezone.utc)
            audit(self.db, actor_id, "outgoing.revoke", hook_id, bot_id=bot_id)
        await self.db.commit()


async def enqueue_outgoing(db: AsyncSession,chat_id: int,message_id: int,content: str, *, trigger: str | None = None) -> None:
    """Called under the chat lock, in the message's existing transaction."""
    hosts=allowed_hosts()
    token=first_token(content) if trigger is None else trigger
    if not hosts or not token or len(token)>64:
        return
    now=datetime.now(timezone.utc)
    rows=(await db.execute(select(OutgoingWebhook.id,OutgoingWebhook.target_url)
        .join(User,User.id==OutgoingWebhook.bot_id).where(
            OutgoingWebhook.chat_id==chat_id,OutgoingWebhook.trigger==token,
            OutgoingWebhook.revoked_at.is_(None),OutgoingWebhook.expires_at>now,
            User.is_bot.is_(True),User.is_active.is_(True),
        ))).all()
    ids=[]
    for row in rows:
        try:
            parse_target(row.target_url,hosts)
            ids.append(row.id)
        except BlockedTarget:
            continue
    if not ids:
        return
    pending=dict((await db.execute(select(OutgoingDelivery.webhook_id,func.count(OutgoingDelivery.id)).where(
        OutgoingDelivery.webhook_id.in_(ids),OutgoingDelivery.state.in_(("pending","sending")),
    ).group_by(OutgoingDelivery.webhook_id))).all())
    saturated=[hook_id for hook_id in ids if pending.get(hook_id,0)>=MAX_PENDING]
    if saturated:
        await db.execute(update(OutgoingWebhook).where(OutgoingWebhook.id.in_(saturated),OutgoingWebhook.dropped_count<2**31-1)
                         .values(dropped_count=OutgoingWebhook.dropped_count+1))
    db.add_all(OutgoingDelivery(webhook_id=hook_id,message_id=message_id) for hook_id in ids if hook_id not in saturated)
