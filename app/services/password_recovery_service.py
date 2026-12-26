"""Administrator-assisted recovery for active, non-privileged human accounts."""
import asyncio
import hashlib
import hmac
import logging
from datetime import datetime, timezone

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import rate_limit
from app.core.server_roles import is_primary_admin, is_server_admin
from app.models.user import User
from app.services.auth_service import _hash_password, _verify_password
from app.services.password_recovery_store import PasswordRecoveryStore, RECOVERY_TTL, recovery_digest, password_fingerprint
from app.services.token_service import revoke_all, session_active
from app.ws.pubsub import publish

logger = logging.getLogger(__name__)
INVALID_CODE = "Invalid or expired recovery code"
UNAVAILABLE = "Password recovery is temporarily unavailable"


def eligible_target(user: User | None) -> bool:
    return bool(user and user.is_active and not user.is_bot and not is_server_admin(user))


def eligible_issuer(user: User | None) -> bool:
    return bool(user and user.is_active and not user.is_bot and is_primary_admin(user))


class PasswordRecoveryService:
    def __init__(self, db: AsyncSession, redis):
        self.db = db
        self.redis = redis
        self.store = PasswordRecoveryStore(redis)

    async def lock_users(self, *ids: int) -> dict[int, User]:
        # Deterministic order prevents two simultaneous administrator
        # operations from acquiring the same pair in opposite order.
        rows = await self.db.scalars(
            select(User).where(User.id.in_(ids)).order_by(User.id)
            .with_for_update().execution_options(populate_existing=True)
        )
        return {user.id: user for user in rows}

    async def issue(self, issuer_id: int, issuer_sid: str, target_id: int, admin_password: str) -> dict:
        if issuer_id == target_id:
            raise HTTPException(403, "Recovery is not available for administrators")
        try:
            await rate_limit(self.redis, f"password-reset:issue:issuer:{issuer_id}", 10, seconds=RECOVERY_TTL)
            users = await self.lock_users(issuer_id, target_id)
            issuer, target = users.get(issuer_id), users.get(target_id)
            if not eligible_issuer(issuer):
                raise HTTPException(403, "Primary administrator only")
            if target is None:
                raise HTTPException(404, "User not found")
            if not eligible_target(target):
                raise HTTPException(403, "Recovery is not available for this account")
            if not await asyncio.to_thread(_verify_password, admin_password, issuer.password_hash):
                raise HTTPException(400, "Incorrect administrator password")
            if not await session_active(self.redis, issuer_id, issuer_sid):
                raise HTTPException(401, "Invalid token")
            await rate_limit(self.redis, f"password-reset:issue:target:{target_id}", 5, seconds=RECOVERY_TTL)
            code = await self.store.issue(target_id, issuer_id, password_fingerprint(target.password_hash), password_fingerprint(issuer.password_hash))
            target.recovery_requested_at = datetime.now(timezone.utc)
            await self.db.commit()
            await publish(target_id, {"type": "password_recovery_requested", "user_id": target_id})
        except RedisError:
            raise HTTPException(503, UNAVAILABLE) from None
        logger.info("Password recovery issued actor_id=%d target_id=%d", issuer_id, target_id)
        return {"code": code, "expires_in": RECOVERY_TTL}

    async def reset(self, username: str, code: str, new_password: str, ip: str) -> None:
        try:
            username_digest = hashlib.sha256(username.encode()).hexdigest()[:32]
            await rate_limit(self.redis, f"password-reset:redeem:ip:{ip}", 30, seconds=60)
            await rate_limit(self.redis, f"password-reset:redeem:pair:{ip}:{username_digest}", 10, seconds=RECOVERY_TTL)
            target_id = await self.db.scalar(select(User.id).where(User.username == username))
            if target_id is None:
                raise HTTPException(400, INVALID_CODE)
            record = await self.store.get(target_id)
            if not record or not hmac.compare_digest(record.digest, recovery_digest(code)):
                raise HTTPException(400, INVALID_CODE)
            users = await self.lock_users(target_id, record.issuer_id)
            target, issuer = users.get(target_id), users.get(record.issuer_id)
            current = await self.store.get(target_id)
            if not eligible_target(target) or target.username != username or not eligible_issuer(issuer):
                raise HTTPException(400, INVALID_CODE)
            if (not hmac.compare_digest(record.target_fingerprint, password_fingerprint(target.password_hash))
                    or not hmac.compare_digest(record.issuer_fingerprint, password_fingerprint(issuer.password_hash))):
                raise HTTPException(400, INVALID_CODE)
            if current != record or not await self.store.current(record):
                raise HTTPException(400, INVALID_CODE)
            hashed = await asyncio.to_thread(_hash_password, new_password)
            # Expiry, reissue and issuer epoch are checked atomically even if
            # bcrypt took longer than expected. No code can succeed twice.
            if not await self.store.consume(target_id, record):
                raise HTTPException(400, INVALID_CODE)
            target.password_hash = hashed
            target.recovery_used_at = datetime.now(timezone.utc)
            await self.db.flush()
            # Inform any still-connected device that a code has been consumed
            # before revoke_all disconnects it. The timestamp is committed
            # with the password and remains visible on later sign-in.
            await publish(target_id, {"type": "password_recovery_used", "user_id": target_id})
            # Same exclusive row lock as ordinary password change; login
            # holds a shared lock while creating its Redis session.
            await revoke_all(self.redis, target_id)
            await self.db.commit()
        except RedisError:
            raise HTTPException(503, UNAVAILABLE) from None
        logger.info("Password recovery redeemed actor_id=%d target_id=%d", record.issuer_id, target_id)

    async def cancel(self, user_id: int) -> None:
        try:
            user = (await self.lock_users(user_id)).get(user_id)
            if user is None or not user.is_active or user.is_bot:
                raise HTTPException(404, "User not found")
            cancelled = await self.store.cancel_target(user_id)
            await self.db.commit()
        except RedisError:
            raise HTTPException(503, UNAVAILABLE) from None
        if cancelled:
            await publish(user_id, {"type": "password_recovery_cancelled", "user_id": user_id})
