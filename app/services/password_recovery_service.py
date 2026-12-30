"""Administrator-assisted recovery for active, non-privileged human accounts."""
import asyncio
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import rate_limit
from app.core.server_roles import is_primary_admin, is_server_admin
from app.models.user import User
from app.repositories.recovery_code_repo import RecoveryCodeRepository
from app.services.admin_audit import audit
from app.services.auth_service import _hash_password, _verify_password, require_new_password
from app.services.password_recovery_store import PasswordRecoveryStore, RECOVERY_TTL, recovery_digest, password_fingerprint
from app.services.token_service import advance_account_session_epoch, revoke_all, session_active
from app.services.totp_management_service import require_fresh_factor
from app.ws.pubsub import publish

logger = logging.getLogger(__name__)
INVALID_CODE = "Invalid or expired recovery code"
UNAVAILABLE = "Password recovery is temporarily unavailable"
PERSONAL_PREFIX = "msng_saved_"
PERSONAL_COUNT = 5
PERSONAL_LIFETIME = timedelta(days=365)


def eligible_target(user: User | None) -> bool:
    return bool(user and user.is_active and not user.is_bot and not is_server_admin(user))


def eligible_issuer(user: User | None) -> bool:
    return bool(user and user.is_active and not user.is_bot and is_primary_admin(user))


def eligible_personal(user: User | None) -> bool:
    # Main owner remains recoverable only through the local operator tool.
    return bool(user and user.is_active and not user.is_bot and not is_primary_admin(user))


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

    async def personal_status(self, user: User) -> dict:
        if not eligible_personal(user):
            raise HTTPException(403, "Personal recovery is not available for this account")
        return await RecoveryCodeRepository(self.db).status(user.id, datetime.now(timezone.utc))

    async def manage_personal(self, user_id: int, sid: str, password: str, *, generate: bool,
                              method: str | None = None, code: str | None = None, ip: str = "unknown", factor_epoch: int = 0) -> dict:
        try:
            await rate_limit(self.redis, f"password-reset:personal:manage:{user_id}", 5, seconds=RECOVERY_TTL)
            user = (await self.lock_users(user_id)).get(user_id)
            if not eligible_personal(user):
                raise HTTPException(403, "Personal recovery is not available for this account")
            if not await asyncio.to_thread(_verify_password, password, user.password_hash):
                raise HTTPException(400, "Incorrect current password")
            if user.factor_session_epoch != factor_epoch or not await session_active(self.redis, user_id, sid):
                raise HTTPException(401, "Invalid token")
            await require_fresh_factor(self.db, self.redis, user, method, code, ip)
            repo = RecoveryCodeRepository(self.db)
            if generate:
                codes = [PERSONAL_PREFIX + secrets.token_urlsafe(32) for _ in range(PERSONAL_COUNT)]
                expiry = datetime.now(timezone.utc) + PERSONAL_LIFETIME
                await repo.replace(user_id, [recovery_digest(code) for code in codes], expiry)
                result = {"codes": codes, "count": PERSONAL_COUNT, "expires_at": expiry}
            else:
                await repo.clear(user_id)
                result = {"count": 0, "expires_at": None}
            if not await session_active(self.redis, user_id, sid):
                raise HTTPException(401, "Invalid token")
            await self.db.commit()
            return result
        except RedisError:
            raise HTTPException(503, UNAVAILABLE) from None

    async def reset_personal(self, target_id: int, username: str, code: str, new_password: str) -> None:
        require_new_password(new_password)
        target = (await self.lock_users(target_id)).get(target_id)
        repo = RecoveryCodeRepository(self.db)
        if (not eligible_personal(target) or target.username != username
                or not await repo.contains(target_id, recovery_digest(code), datetime.now(timezone.utc))):
            raise HTTPException(400, INVALID_CODE)
        hashed = await asyncio.to_thread(_hash_password, new_password)
        # Recheck the deadline after bcrypt. The user lock serializes reset,
        # regeneration, ordinary password changes and privilege changes.
        if not await repo.contains(target_id, recovery_digest(code), datetime.now(timezone.utc)):
            raise HTTPException(400, INVALID_CODE)
        target.password_hash = hashed
        advance_account_session_epoch(target)
        target.recovery_used_at = datetime.now(timezone.utc)
        await repo.clear(target_id)
        await self.store.invalidate(target_id)
        await self.db.flush()
        await publish(target_id, {"type": "password_recovery_used", "user_id": target_id})
        await revoke_all(self.redis, target_id)
        await self.db.commit()
        logger.info("Personal password recovery redeemed target_id=%d", target_id)

    async def issue(self, issuer_id: int, issuer_sid: str, target_id: int, admin_password: str, *,
                    method: str | None = None, code: str | None = None, ip: str = "unknown", factor_epoch: int = 0) -> dict:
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
            if issuer.factor_session_epoch != factor_epoch or not await session_active(self.redis, issuer_id, issuer_sid):
                raise HTTPException(401, "Invalid token")
            await require_fresh_factor(self.db, self.redis, issuer, method, code, ip)
            await rate_limit(self.redis, f"password-reset:issue:target:{target_id}", 5, seconds=RECOVERY_TTL)
            target.recovery_requested_at = datetime.now(timezone.utc)
            audit(self.db, issuer_id, "user.issue_reset", target_id)
            await self.db.flush()
            code = await self.store.issue(
                target_id, issuer_id, password_fingerprint(target.password_hash),
                password_fingerprint(issuer.password_hash), issuer_sid=issuer_sid,
            )
            if code is None:
                raise HTTPException(401, "Invalid token")
            try:
                await self.db.commit()
            except Exception:
                record = await self.store.get(target_id)
                if record and hmac.compare_digest(record.digest, recovery_digest(code)):
                    await self.store.consume(target_id, record)
                raise
            await publish(target_id, {"type": "password_recovery_requested", "user_id": target_id})
        except RedisError:
            raise HTTPException(503, UNAVAILABLE) from None
        logger.info("Password recovery issued actor_id=%d target_id=%d", issuer_id, target_id)
        return {"code": code, "expires_in": RECOVERY_TTL}

    async def reset(self, username: str, code: str, new_password: str, ip: str) -> None:
        require_new_password(new_password)
        try:
            username_digest = hashlib.sha256(username.encode()).hexdigest()[:32]
            await rate_limit(self.redis, f"password-reset:redeem:ip:{ip}", 30, seconds=60)
            await rate_limit(self.redis, f"password-reset:redeem:pair:{ip}:{username_digest}", 10, seconds=RECOVERY_TTL)
            target_id = await self.db.scalar(select(User.id).where(User.username == username))
            if target_id is None:
                raise HTTPException(400, INVALID_CODE)
            if code.startswith(PERSONAL_PREFIX):
                await self.reset_personal(target_id, username, code, new_password)
                return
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
            await RecoveryCodeRepository(self.db).clear(target_id)
            target.password_hash = hashed
            advance_account_session_epoch(target)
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
