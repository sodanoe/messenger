"""Durable, bounded asynchronous webhook delivery; no response-driven actions."""
import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import aliased, undefer
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError as DatabaseTimeoutError

from app.core.database import AsyncSessionLocal
from app.core.outgoing_transport import BlockedTarget, parse_target, send_signed
from app.core.rate_limit import rate_limit
from app.core.redis_client import get_redis
from app.crypto.service import async_decrypt_text
from app.models.chat import Chat, ChatMessage, ChatType
from app.models.outgoing_webhook import OutgoingDelivery, OutgoingWebhook
from app.models.user import User
from app.services.outgoing_webhook_service import allowed_hosts, first_token
from app.schemas.rich import RICH_FORMAT
from app.crypto.rich import RichIntegrityError
from app.services.rich_message import read_rich_message
from app.services.rich_content import rich_trigger_token

logger=logging.getLogger(__name__)
MAX_ATTEMPTS=3
MAX_AGE=timedelta(hours=1)
TERMINAL=("delivered","failed","cancelled")


@dataclass(frozen=True)
class Claim:
    id: int
    hook_id: int
    attempt: int


@dataclass(frozen=True)
class Payload:
    url: str
    secret: str
    body: bytes


async def claim_next() -> Claim | None:
    now=datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        item=await db.scalar(select(OutgoingDelivery).where(
            OutgoingDelivery.state.in_(("pending","sending")),OutgoingDelivery.next_attempt_at<=now,
            OutgoingDelivery.attempts<MAX_ATTEMPTS,OutgoingDelivery.created_at>now-MAX_AGE,
        ).order_by(OutgoingDelivery.next_attempt_at,OutgoingDelivery.id).limit(1).with_for_update(skip_locked=True))
        if item is None:
            return None
        item.attempts+=1
        item.state="sending"
        item.next_attempt_at=now+timedelta(seconds=60)
        result=Claim(item.id,item.webhook_id,item.attempts)
        await db.commit()
        return result


async def load_payload(claim: Claim) -> Payload | None:
    sender=aliased(User)
    now=datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        stmt=(select(OutgoingWebhook,ChatMessage).options(undefer(ChatMessage.rich_content_encrypted))
              .join(OutgoingDelivery,OutgoingDelivery.webhook_id==OutgoingWebhook.id)
              .join(ChatMessage,ChatMessage.id==OutgoingDelivery.message_id)
              .join(Chat,Chat.id==OutgoingWebhook.chat_id)
              .join(User,User.id==OutgoingWebhook.bot_id)
              .join(sender,sender.id==ChatMessage.sender_id)
              .where(OutgoingDelivery.id==claim.id,OutgoingDelivery.state=="sending",OutgoingDelivery.attempts==claim.attempt,
                     OutgoingWebhook.revoked_at.is_(None),OutgoingWebhook.expires_at>now,
                     Chat.type==ChatType.group,Chat.archived.is_(False),
                     ChatMessage.chat_id==Chat.id,ChatMessage.is_deleted.is_(False),
                     User.is_active.is_(True),User.is_bot.is_(True),sender.is_bot.is_(False)))
        row=(await db.execute(stmt)).one_or_none()
        if row is None:
            return None
        hook,message=row
        parse_target(hook.target_url,allowed_hosts())
        if message.content_format == RICH_FORMAT:
            try:
                decoded = await read_rich_message(message)
            except RichIntegrityError:
                return None
            content, token = decoded.projection, rich_trigger_token(decoded.document)
        else:
            content=await async_decrypt_text(message.content_encrypted)
            token=first_token(content)
        if token!=hook.trigger:
            return None
        secret=await async_decrypt_text(hook.secret_encrypted)
        body=json.dumps({"event":"message.created","delivery_id":claim.id,"chat_id":hook.chat_id,
                         "message_id":message.id,"sender_id":message.sender_id,"text":content,
                         "created_at":message.created_at.isoformat()},ensure_ascii=False,separators=(",",":")).encode()
        return Payload(hook.target_url,secret,body)


def classify_status(status: int) -> tuple[str,bool]:
    if 200<=status<300:
        return "delivered",False
    if status==429 or 500<=status<600:
        return "http_error",True
    return "http_error",False


async def finish(claim: Claim,result: str,*,retry: bool=False,http_status: int | None=None,delay: int | None=None) -> None:
    now=datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        # Membership deletion cascades hook -> deliveries; retain the same
        # lock order to avoid a deadlock against that cascade.
        hook=await db.scalar(select(OutgoingWebhook).where(OutgoingWebhook.id==claim.hook_id).with_for_update())
        if hook is None:
            return
        delivery=await db.scalar(select(OutgoingDelivery).where(
            OutgoingDelivery.id==claim.id,OutgoingDelivery.state=="sending",
            OutgoingDelivery.attempts==claim.attempt,
        ).with_for_update())
        if delivery is None:
            return
        will_retry=retry and claim.attempt<MAX_ATTEMPTS and delivery.created_at>now-MAX_AGE and hook.revoked_at is None
        delivery.state="pending" if will_retry else result if result in TERMINAL else "failed"
        delivery.next_attempt_at=now+timedelta(seconds=delay or (15 if claim.attempt==1 else 60)) if will_retry else now
        hook.last_result="retrying" if will_retry else result
        hook.last_http_status=http_status
        hook.last_attempt_at=now
        await db.commit()


async def deliver(claim: Claim) -> None:
    try:
        payload=await load_payload(claim)
    except BlockedTarget:
        await finish(claim,"blocked_target")
        return
    except (OperationalError, InterfaceError, DatabaseTimeoutError, TimeoutError) as error:
        # A temporary database failure is not proof of an invalid payload.
        logger.warning("Outgoing webhook payload temporarily unavailable (%s)", type(error).__name__)
        await finish(claim, "payload_error", retry=True)
        return
    except Exception as error:
        # No ciphertext, key, URL, payload or remote response in the log.
        logger.warning("Outgoing webhook payload unavailable (%s)",type(error).__name__)
        await finish(claim,"payload_error")
        return
    if payload is None:
        await finish(claim,"cancelled")
        return
    try:
        redis=get_redis()
        await rate_limit(redis,"outgoing:global",300)
        await rate_limit(redis,f"outgoing:hook:{claim.hook_id}",60)
        status=await send_signed(payload.url,allowed_hosts(),payload.secret,claim.id,
                                 int(datetime.now(timezone.utc).timestamp()),payload.body)
    except BlockedTarget:
        await finish(claim,"blocked_target")
    except HTTPException as error:
        await finish(claim,"rate_limited",retry=True,delay=int((error.headers or {}).get("Retry-After","30")))
    except Exception as error:
        logger.warning("Outgoing webhook delivery failed (%s)",type(error).__name__)
        await finish(claim,"network_error",retry=True)
    else:
        result,retry=classify_status(status)
        await finish(claim,result,retry=retry,http_status=status)


async def cleanup() -> None:
    now=datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        # Reclaim abandoned final claims and expire old queued events.
        await db.execute(update(OutgoingDelivery).where(
            OutgoingDelivery.state.in_(("pending","sending")),OutgoingDelivery.next_attempt_at<=now,
            ((OutgoingDelivery.attempts>=MAX_ATTEMPTS)|(OutgoingDelivery.created_at<=now-MAX_AGE)),
        ).values(state="failed",next_attempt_at=now))
        await db.execute(delete(OutgoingDelivery).where(
            OutgoingDelivery.state.in_(TERMINAL),OutgoingDelivery.next_attempt_at<now-timedelta(days=7),
        ))
        await db.commit()


async def outgoing_loop() -> None:
    """One bounded worker per API process; SKIP LOCKED coordinates workers."""
    last_cleanup=0.0
    while True:
        try:
            if monotonic()-last_cleanup>=60:
                await cleanup()
                last_cleanup=monotonic()
            claim=await claim_next()
            if claim is None:
                await asyncio.sleep(3)
            else:
                await deliver(claim)
        except Exception as error:
            logger.warning("Outgoing webhook worker unavailable (%s)",type(error).__name__)
            await asyncio.sleep(3)
