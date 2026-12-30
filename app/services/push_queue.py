"""Private, explicitly disabled Web Push outbox and injected mock worker.

The application only enqueues when the queue flag is enabled; it never
starts a Push worker. Processing requires an explicit injected provider
and session authority, so no outbound transport or credentials are loaded.
"""
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable
from uuid import UUID

from cryptography.exceptions import InvalidTag
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.push_enrollment import allowed_providers, validate_endpoint
from app.crypto.push import decrypt_subscription
from app.models.chat import Chat, ChatMember, ChatMessage, ChatType
from app.models.thread import ThreadFollow
from app.models.user import User
from app.models.push_delivery import PushDelivery
from app.models.push_subscription import PushSubscription
from app.schemas.push import PushEnrollment
from app.services.push_delivery_policy import DeliveryResult, MAX_ATTEMPTS, PushProvider, attempt_delivery, should_send
from app.services.push_dispatch import FRESH_WINDOW, MAX_TARGETS, candidate_query, recipient_context
from app.services.push_enrollment import enrollment_enabled

logger = logging.getLogger(__name__)
MAX_QUEUE_ROWS = 10000
MAX_PENDING_PER_DEVICE = 20
LEASE = timedelta(seconds=45)
TERMINAL_RETENTION = timedelta(hours=1)
TERMINAL = ("delivered", "failed", "cancelled")
# Application-private advisory lock key; try-lock avoids blocking ordinary
# message transactions while coordinating the global outbox storage budget.
QUEUE_BUDGET_LOCK = 0x4D534E4750555348


def queue_enabled() -> bool:
    return settings.WEB_PUSH_QUEUE_ENABLED and enrollment_enabled()


def enqueue_candidates(message_id: int, now: datetime):
    pending_count = select(func.count()).select_from(PushDelivery).where(
        PushDelivery.subscription_id == PushSubscription.id,
        PushDelivery.state.in_(("pending", "sending")),
    ).correlate(PushSubscription).scalar_subquery()
    base = candidate_query(message_id, now)
    mentioned = base.selected_columns.mentioned
    blocked = base.selected_columns.blocked
    return base.with_only_columns(
        PushSubscription.id, PushSubscription.generation,
        maintain_column_froms=True,
    ).where(
        pending_count < MAX_PENDING_PER_DEVICE,
        User.notification_level.in_(("all", "mentions")),
        ChatMember.notifications_muted.is_not(True),
        ~blocked,
        (User.notification_level == "all") | mentioned | (Chat.type == ChatType.direct),
        ChatMessage.group_mention.is_(None) | mentioned,
        ChatMessage.thread_root_id.is_(None) | ThreadFollow.following.is_(True) | mentioned | (Chat.type == ChatType.direct),
    )


async def enqueue_push(db: AsyncSession, message_id: int, now: datetime | None = None) -> int:
    """Atomic enqueue within an already-created message's transaction."""
    if not queue_enabled():
        return 0
    now = now or datetime.now(timezone.utc)
    if not await db.scalar(select(func.pg_try_advisory_xact_lock(QUEUE_BUDGET_LOCK))):
        return 0
    rows = await db.scalar(select(func.count()).select_from(PushDelivery))
    capacity = min(MAX_TARGETS, MAX_QUEUE_ROWS - int(rows or 0))
    if capacity <= 0:
        return 0
    candidates = (await db.execute(enqueue_candidates(message_id, now).limit(capacity))).all()
    if not candidates:
        return 0
    values = [
        {"subscription_id": sub_id, "subscription_generation": generation, "message_id": message_id,
         "created_at": now, "next_attempt_at": now, "attempts": 0, "state": "pending"}
        for sub_id, generation in candidates
    ]
    statement = insert(PushDelivery).values(values).on_conflict_do_nothing(
        index_elements=[PushDelivery.subscription_id, PushDelivery.message_id],
    ).returning(PushDelivery.id)
    return len((await db.execute(statement)).all())


async def enqueue_push_if_enabled(db: AsyncSession, message_id: int) -> None:
    """Do not let optional queue failures invalidate an ordinary message."""
    if not queue_enabled():
        return
    try:
        # SAVEPOINT isolates only this optional feature; same committed
        # message transaction, no outbox event for a rolled-back message.
        async with db.begin_nested():
            await enqueue_push(db, message_id)
    except SQLAlchemyError as error:
        logger.warning("Push enqueue unavailable (%s)", type(error).__name__)


@dataclass(frozen=True)
class PushClaim:
    id: int
    message_id: int
    subscription_id: UUID
    subscription_generation: int
    attempt: int
    created_at: datetime


def claim_query(now: datetime):
    return select(PushDelivery).where(
        PushDelivery.state.in_(("pending", "sending")), PushDelivery.next_attempt_at <= now,
        PushDelivery.attempts < MAX_ATTEMPTS, PushDelivery.created_at > now-FRESH_WINDOW,
    ).order_by(PushDelivery.next_attempt_at, PushDelivery.id).limit(1).with_for_update(skip_locked=True)


async def claim_next(db: AsyncSession, now: datetime) -> PushClaim | None:
    if not queue_enabled():
        return None
    item = await db.scalar(claim_query(now))
    if item is None:
        return None
    item.attempts += 1
    item.state = "sending"
    item.next_attempt_at = now + LEASE
    claim = PushClaim(item.id, item.message_id, item.subscription_id,
                      item.subscription_generation, item.attempts, item.created_at)
    await db.commit()
    return claim


def transition(claim: PushClaim, result: DeliveryResult, now: datetime) -> tuple[str, datetime]:
    if result == DeliveryResult.RETRY and claim.attempt < MAX_ATTEMPTS:
        delay = timedelta(seconds=15 if claim.attempt == 1 else 60)
        if now + delay < claim.created_at + FRESH_WINDOW:
            return "pending", now + delay
    if result == DeliveryResult.DELIVERED:
        return "delivered", now
    if result in (DeliveryResult.SUPPRESSED, DeliveryResult.REVOKE):
        return "cancelled", now
    return "failed", now


def claim_matches(claim: PushClaim):
    return (
        PushDelivery.id == claim.id, PushDelivery.state == "sending",
        PushDelivery.attempts == claim.attempt,
        PushDelivery.subscription_id == claim.subscription_id,
        PushDelivery.subscription_generation == claim.subscription_generation,
    )


async def finish_claim(db: AsyncSession, claim: PushClaim, result: DeliveryResult, now: datetime) -> None:
    if result == DeliveryResult.REVOKE:
        # Lock order subscription -> cascading delivery, not the reverse.
        # A late response cannot revoke a renewed subscription or stale job.
        live_claim = select(PushDelivery.id).where(*claim_matches(claim)).exists()
        await db.execute(delete(PushSubscription).where(
            PushSubscription.id == claim.subscription_id,
            PushSubscription.generation == claim.subscription_generation, live_claim,
        ))
    state, next_attempt = transition(claim, result, now)
    await db.execute(update(PushDelivery).where(*claim_matches(claim)).values(
        state=state, next_attempt_at=next_attempt,
    ))
    await db.commit()


async def load_attempt(db: AsyncSession, claim: PushClaim, now: datetime):
    # Candidate query includes current message, membership, read state,
    # mention snapshots, DND/mute/block, factor epoch, recipient activation.
    current_claim = select(PushDelivery.id).where(*claim_matches(claim)).exists()
    query = candidate_query(claim.message_id, now).where(
        PushSubscription.id == claim.subscription_id,
        PushSubscription.generation == claim.subscription_generation,
        current_claim,
    ).limit(1)
    return (await db.execute(query)).one_or_none()


async def process_one(session_factory, provider: PushProvider,
                      session_check: Callable[[int, str], Awaitable[bool]], *,
                      now: datetime | None = None) -> DeliveryResult | None:
    """Claim and deliver a single explicitly requested mock job; no loop."""
    fixed_now = now
    now = fixed_now or datetime.now(timezone.utc)
    if not queue_enabled():
        return None
    async with session_factory() as db:
        claim = await claim_next(db, now)
    if claim is None:
        return None
    try:
        now = fixed_now or datetime.now(timezone.utc)
        async with session_factory() as db:
            row = await load_attempt(db, claim, now)
        result = DeliveryResult.SUPPRESSED
        if row is not None and queue_enabled():
            subscription = row[0]
            try:
                active = await asyncio.wait_for(session_check(subscription.user_id, subscription.session_id), timeout=3)
            except Exception:
                # A session authority failure cannot grant delivery.
                active = False
            now = fixed_now or datetime.now(timezone.utc)
            context = recipient_context(row, claim.message_id, active is True)
            if queue_enabled() and now < claim.created_at + FRESH_WINDOW and should_send(context, now):
                try:
                    data = PushEnrollment.model_validate(decrypt_subscription(
                        subscription.user_id, subscription.id, subscription.subscription_cipher,
                    ))
                    validate_endpoint(data.endpoint, allowed_providers(settings.WEB_PUSH_PROVIDER_HOSTS))
                except (ValueError, TypeError, InvalidTag):
                    # Unsafe/corrupt destination is never a reason to send.
                    # Keep enrollment metadata for explicit user revocation;
                    # provider gone (404/410) is the authoritative auto-revoke.
                    result = DeliveryResult.SUPPRESSED
                else:
                    # No real adapter is supplied by the app; only injected
                    # local/mock provider and generic payload.
                    result = await attempt_delivery(provider, data.model_dump(mode="json"), context, now, claim.attempt)
    except (SQLAlchemyError, TimeoutError, ConnectionError):
        result = DeliveryResult.RETRY
    except Exception as error:
        # Never log endpoints, keys, payload or provider response.
        logger.warning("Mock push attempt discarded (%s)", type(error).__name__)
        result = DeliveryResult.DISCARDED
    now = fixed_now or datetime.now(timezone.utc)
    async with session_factory() as db:
        await finish_claim(db, claim, result, now)
    return result


async def cleanup_push_queue(db: AsyncSession, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    await db.execute(update(PushDelivery).where(
        PushDelivery.state.in_(("pending", "sending")),
        PushDelivery.next_attempt_at <= now,
        (PushDelivery.attempts >= MAX_ATTEMPTS) | (PushDelivery.created_at <= now-FRESH_WINDOW),
    ).values(state="failed", next_attempt_at=now))
    await db.execute(delete(PushDelivery).where(
        PushDelivery.state.in_(TERMINAL), PushDelivery.next_attempt_at < now-TERMINAL_RETENTION,
    ))
    await db.commit()
