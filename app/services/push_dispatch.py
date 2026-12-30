"""Bounded server-side recipient resolution for an injected mock provider.

Not called by the production message path: no configured provider, no job
queue or retry scheduler. This makes the complete enrollment -> policy ->
generic mock delivery -> revoke path testable without API credentials or
network traffic.
"""
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.push_enrollment import allowed_providers, validate_endpoint
from app.crypto.push import decrypt_subscription
from app.models.chat import Chat, ChatMember, ChatMessage, ChatType
from app.models.mention import GroupMentionRecipient, MessageMention
from app.models.push_subscription import PushSubscription
from app.models.thread import ThreadFollow
from app.models.user import User
from app.models.user_block import UserBlock
from app.schemas.push import PushEnrollment
from app.services.push_delivery_policy import MAX_ATTEMPTS, DeliveryResult, PushContext, PushProvider, attempt_delivery, should_send

MAX_TARGETS = 50
FRESH_WINDOW = timedelta(minutes=10)


def candidate_query(message_id: int, now: datetime):
    mentioned = or_(
        select(MessageMention.message_id).where(
            MessageMention.message_id == ChatMessage.id, MessageMention.user_id == User.id,
        ).exists(),
        select(GroupMentionRecipient.message_id).where(
            GroupMentionRecipient.message_id == ChatMessage.id, GroupMentionRecipient.member_id == ChatMember.id,
        ).exists(),
    ).label("mentioned")
    blocked = select(UserBlock.blocker_id).where(or_(
        and_(UserBlock.blocker_id == User.id, UserBlock.blocked_id == ChatMessage.sender_id),
        and_(UserBlock.blocker_id == ChatMessage.sender_id, UserBlock.blocked_id == User.id),
    )).exists().label("blocked")
    # Only metadata needed for authoritative eligibility; encrypted content,
    # message previews, display names and attachment URLs are never selected.
    return select(
        PushSubscription, User.notification_level, User.dnd_until,
        User.dnd_schedule_start, User.dnd_schedule_end, User.dnd_schedule_timezone,
        ChatMember.notifications_muted, ChatMember.last_read_message_id,
        ChatMessage.thread_root_id, ChatMessage.group_mention, Chat.type,
        ThreadFollow.following, ThreadFollow.last_read_reply_id, mentioned, blocked,
    ).select_from(ChatMessage).join(Chat, Chat.id == ChatMessage.chat_id).join(
        ChatMember, ChatMember.chat_id == Chat.id,
    ).join(User, User.id == ChatMember.user_id).join(PushSubscription, PushSubscription.user_id == User.id).outerjoin(
        ThreadFollow, and_(ThreadFollow.user_id == User.id, ThreadFollow.chat_id == Chat.id,
                           ThreadFollow.root_id == ChatMessage.thread_root_id),
    ).where(
        ChatMessage.id == message_id, ChatMessage.is_deleted.is_(False),
        ChatMessage.created_at >= now - FRESH_WINDOW, ChatMessage.created_at <= now,
        Chat.archived.is_(False), User.id != ChatMessage.sender_id,
        User.is_active.is_(True), User.is_bot.is_(False),
        PushSubscription.expires_at > now, PushSubscription.factor_epoch == User.factor_session_epoch,
    ).order_by(PushSubscription.id).limit(MAX_TARGETS)


def recipient_context(row, message_id: int, session_active: bool) -> PushContext:
    (subscription, level, dnd_until, start, end, zone, muted, read_through,
     thread_root, group_mention, chat_type, following, thread_read, mentioned, blocked) = row
    direct = chat_type == ChatType.direct
    read_id = thread_read if thread_root is not None else read_through
    eligible = (not group_mention or bool(mentioned)) and not (read_id is not None and read_id >= message_id)
    return PushContext(
        authorized=eligible, session_active=session_active, recipient_active=True,
        blocked=bool(blocked), from_self=False, chat_muted=muted, account_level=level,
        mentioned=bool(mentioned), direct=direct,
        thread_allowed=thread_root is None or bool(following) or direct or bool(mentioned),
        expires_at=subscription.expires_at, dnd_until=dnd_until,
        dnd_start=start, dnd_end=end, dnd_timezone=zone,
    )


async def dispatch_for_message(db: AsyncSession, provider: PushProvider, message_id: int,
                               session_check: Callable[[int, str], Awaitable[bool]], *,
                               now: datetime | None = None, attempt: int = 1) -> dict:
    """One bounded explicitly-invoked batch, not a workflow or scheduled job."""
    now = now or datetime.now(timezone.utc)
    hosts = allowed_providers(settings.WEB_PUSH_PROVIDER_HOSTS)
    if not settings.WEB_PUSH_ENROLLMENT_ENABLED or not hosts:
        return {}
    if not 1 <= attempt <= MAX_ATTEMPTS:
        return {}
    rows = (await db.execute(candidate_query(message_id, now))).all()
    results = {}
    seen = set()
    for row in rows[:MAX_TARGETS]:
        subscription = row[0]
        if subscription.id in seen:
            continue
        seen.add(subscription.id)
        # Recheck ephemeral session validity immediately before a mock
        # attempt. A failed authority lookup must never authorize delivery.
        try:
            active = await session_check(subscription.user_id, subscription.session_id)
        except Exception:
            active = False
        context = recipient_context(row, message_id, active is True)
        if not should_send(context, now):
            results[subscription.id] = DeliveryResult.SUPPRESSED
            continue
        try:
            data = PushEnrollment.model_validate(decrypt_subscription(
                subscription.user_id, subscription.id, subscription.subscription_cipher,
            ))
            validate_endpoint(data.endpoint, hosts)
        except Exception:
            # Corrupt/unapproved records are never sent. Explicitly revoke.
            result = DeliveryResult.REVOKE
        else:
            result = await attempt_delivery(provider, data.model_dump(mode="json"), context, now, attempt)
        if result == DeliveryResult.REVOKE:
            await db.execute(delete(PushSubscription).where(
                PushSubscription.id == subscription.id, PushSubscription.user_id == subscription.user_id,
                PushSubscription.endpoint_digest == subscription.endpoint_digest,
                PushSubscription.session_id == subscription.session_id,
                PushSubscription.factor_epoch == subscription.factor_epoch,
                PushSubscription.generation == subscription.generation,
            ))
        results[subscription.id] = result
    if DeliveryResult.REVOKE in results.values():
        await db.commit()
    return results
