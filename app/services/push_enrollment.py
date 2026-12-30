"""Bounded current-session enrollment, with no provider delivery path."""
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.push_enrollment import allowed_providers, validate_endpoint
from app.crypto.push import encrypt_subscription, endpoint_digest
from app.models.push_subscription import PushSubscription
from app.models.user import User
from app.schemas.push import PushEnrollment, PushEnrollmentRecord

MAX_DEVICES = 5
MAX_AGE = timedelta(days=90)


def enrollment_enabled() -> bool:
    return bool(settings.WEB_PUSH_ENROLLMENT_ENABLED and settings.WEB_PUSH_PUBLIC_KEY
                and allowed_providers(settings.WEB_PUSH_PROVIDER_HOSTS))


def expires_at(value: PushEnrollment, now: datetime) -> datetime:
    expiry = now + MAX_AGE
    if value.expirationTime is not None:
        try:
            expiry = min(expiry, datetime.fromtimestamp(value.expirationTime / 1000, tz=timezone.utc))
        except (OverflowError, OSError, ValueError):
            raise HTTPException(422, "Invalid subscription expiration") from None
    if expiry <= now:
        raise HTTPException(422, "Subscription has expired")
    return expiry


def public_record(row: PushSubscription) -> PushEnrollmentRecord:
    return PushEnrollmentRecord(id=row.id, created_at=row.created_at, expires_at=row.expires_at)


class PushEnrollmentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list(self, user_id: int):
        rows = await self.db.scalars(select(PushSubscription).where(
            PushSubscription.user_id == user_id,
            PushSubscription.expires_at > datetime.now(timezone.utc),
        ).order_by(PushSubscription.created_at).limit(MAX_DEVICES))
        return [public_record(row) for row in rows]

    async def register(self, user_id: int, session_id: str, data: PushEnrollment, factor_epoch: int = 0):
        if not enrollment_enabled():
            raise HTTPException(503, "Web Push enrollment is disabled")
        try:
            endpoint = validate_endpoint(data.endpoint, allowed_providers(settings.WEB_PUSH_PROVIDER_HOSTS))
        except ValueError:
            raise HTTPException(422, "Invalid push provider endpoint") from None
        now = datetime.now(timezone.utc)
        expiry = expires_at(data, now)
        digest = endpoint_digest(endpoint)
        # Serialize per-account quotas without involving the delivery path.
        await self.db.execute(select(User.id).where(User.id == user_id).with_for_update())
        await self.db.execute(delete(PushSubscription).where(
            PushSubscription.expires_at <= now,
            (PushSubscription.user_id == user_id) | (PushSubscription.endpoint_digest == digest),
        ))
        row = await self.db.scalar(select(PushSubscription).where(PushSubscription.endpoint_digest == digest).with_for_update())
        if row is not None and row.user_id != user_id:
            await self.db.rollback()
            raise HTTPException(409, "Subscription cannot be registered")
        if row is None:
            count = await self.db.scalar(select(func.count()).select_from(PushSubscription).where(PushSubscription.user_id == user_id))
            if count >= MAX_DEVICES:
                await self.db.rollback()
                raise HTTPException(409, "Too many push subscriptions")
            row = PushSubscription(id=uuid4(), user_id=user_id, endpoint_digest=digest, created_at=now, generation=1)
            self.db.add(row)
        else:
            row.generation += 1
        row.session_id = session_id
        row.factor_epoch = factor_epoch
        row.expires_at = expiry
        row.subscription_cipher = encrypt_subscription(user_id, row.id, data.model_dump(mode="json"))
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Subscription cannot be registered") from None
        return public_record(row)

    async def revoke(self, user_id: int, subscription_id: UUID):
        # Idempotent and owner-scoped; no information about foreign IDs.
        await self.db.execute(delete(PushSubscription).where(
            PushSubscription.user_id == user_id, PushSubscription.id == subscription_id,
        ))
        await self.db.commit()


async def cleanup_expired_subscriptions(db: AsyncSession) -> None:
    """Remove expired encrypted records even after enrollment is disabled."""
    await db.execute(delete(PushSubscription).where(PushSubscription.expires_at <= datetime.now(timezone.utc)))
    await db.commit()
