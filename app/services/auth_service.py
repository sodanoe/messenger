import asyncio
import hashlib
from datetime import datetime, timezone

import bcrypt
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.password_policy import NewPasswordPolicyError, validate_new_password
from app.core.rate_limit import limit_password_change, rate_limit
from app.core.jwt import (
    JWTError,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
)
from app.models.user import User
from app.models.totp import TotpCredential
from app.schemas.totp import TotpChallenge
from app.services.totp_login_service import TotpLoginService
from app.repositories.invite_repo import InviteRepository
from app.services.invite_service import InviteService
from app.services.session_store import SessionStore
from app.services.password_recovery_store import PasswordRecoveryStore
from app.repositories.user_repo import UserRepository
from app.repositories.recovery_code_repo import RecoveryCodeRepository


def require_new_password(plain: str) -> None:
    try:
        validate_new_password(plain)
    except NewPasswordPolicyError as error:
        raise HTTPException(422, str(error)) from None


def _hash_password(plain: str) -> str:
    require_new_password(plain)
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode()


# Constant public dummy bcrypt hash (not a credential): nonexistent accounts
# take the same password-verification path as existing accounts.
_DUMMY_HASH = "$2b$12$h5GkAMr2db1.PZF/ZnJvQeVWrIBZeBNqLrS7/KjDJX/nalPxS0aoW"


def _verify_password(plain: str, hashed: str) -> bool:
    return len(plain.encode()) <= 72 and bcrypt.checkpw(plain.encode(), hashed.encode())


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.invites = InviteRepository(db)

    def _make_tokens(self, user_id: int, factor_epoch: int = 0) -> tuple[str, str]:
        """Возвращает (access_token, refresh_token)."""
        refresh = create_refresh_token(user_id, factor_epoch)
        return create_access_token(user_id, decode_refresh_token(refresh)[1], factor_epoch), refresh

    async def _store_refresh(self, redis, user_id: int, refresh_token: str, user_agent: str | None = None, *, fresh_account: bool = False) -> None:
        try:
            _, jti = decode_refresh_token(refresh_token)
        except JWTError:
            return
        await SessionStore(redis).issue(user_id,jti,user_agent,fresh_account=fresh_account)

    async def check_rate_limit(self, ip: str, username: str, redis) -> None:
        # A team behind NAT may sign in simultaneously. Limit an account/IP
        # pair sharply without globally locking unrelated users after 5 attempts.
        digest = hashlib.sha256(username.encode()).hexdigest()[:32]
        detail = "Слишком много попыток. Повторите позже."
        await rate_limit(redis, f"login:attempts:ip:{ip}", 60, detail=detail)
        await rate_limit(redis, f"login:attempts:account:{digest}", 30, detail=detail)
        await rate_limit(redis, f"login:attempts:pair:{ip}:{digest}", 5, detail=detail)

    async def register(
        self, username: str, password: str, invite_code: str, redis, user_agent: str | None = None
    ) -> tuple[str, str]:
        require_new_password(password)
        invite = await self.invites.get_unused(invite_code)
        if not invite:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or used invite code",
            )

        if username == settings.ADMIN_USERNAME or await self.users.get_by_username(
            username
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Username already taken"
            )

        loop = asyncio.get_running_loop()
        pw_hash = await loop.run_in_executor(None, _hash_password, password)
        # Password hashing can take time. Revalidate expiry while retaining
        # the same row lock before consuming the invitation.
        if invite.expires_at is not None and invite.expires_at <= datetime.now(timezone.utc):
            raise HTTPException(400,"Invalid or used invite code")
        try:
            user = await self.users.create(username, pw_hash)
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Username already taken")
        await self.invites.mark_used(invite, user.id)
        await self.db.commit()

        access, refresh = self._make_tokens(user.id, user.factor_session_epoch)
        await self._store_refresh(redis, user.id, refresh, user_agent,fresh_account=True)
        return access, refresh

    async def login(self, username: str, password: str, redis, user_agent: str | None = None,
                    *, audience: str = "legacy") -> tuple[str, str] | TotpChallenge:
        user = await self.db.scalar(
            select(User).where(User.username == username).with_for_update(read=True)
        )
        loop = asyncio.get_running_loop()
        ok = await loop.run_in_executor(
            None, _verify_password, password, user.password_hash if user and not user.is_bot else _DUMMY_HASH
        )
        if not user or not ok or not user.is_active or user.is_bot:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
            )

        credential = await self.db.scalar(select(TotpCredential).where(TotpCredential.user_id == user.id))
        if credential is not None:
            return await TotpLoginService(self.db, redis).start(user, credential, audience)

        access, refresh = self._make_tokens(user.id, user.factor_session_epoch)
        await self._store_refresh(redis, user.id, refresh, user_agent)
        return access, refresh

    async def change_password(self, user_id: int, old: str, new: str, redis, *, sid: str, ip: str,
                              method: str | None = None, code: str | None = None, factor_epoch: int = 0) -> None:
        require_new_password(new)
        # Shared worker limits before expensive current-password verification
        # and before taking the exclusive account row lock.
        await limit_password_change(redis, user_id, ip)
        from app.services.token_service import advance_account_session_epoch, revoke_all, session_active
        from app.services.totp_management_service import require_fresh_factor
        from app.services.session_store import version_key
        from app.ws.pubsub import publish

        user = await self.db.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not user or not user.is_active or user.is_bot or not await asyncio.to_thread(
            _verify_password, old, user.password_hash
        ):
            raise HTTPException(400, "Неверный текущий пароль")
        if user.factor_session_epoch != factor_epoch or not await session_active(redis, user_id, sid):
            raise HTTPException(401, "Invalid token")
        generation = await redis.get(version_key(user_id)) or "1"
        mfa = await require_fresh_factor(self.db, redis, user, method, code, ip)
        user.password_hash = await asyncio.to_thread(_hash_password, new)
        advance_account_session_epoch(user)
        await RecoveryCodeRepository(self.db).clear(user_id)
        await PasswordRecoveryStore(redis).invalidate(user_id)
        await self.db.flush()
        # Логин берёт разделяемую блокировку этой строки до выдачи сессии.
        if mfa:
            if not await SessionStore(redis).revoke_all_if_current(user_id, generation, sid):
                raise HTTPException(401, "Invalid token")
            await self.db.commit()
            await publish(user_id, {"type": "revoke"})
        else:
            await revoke_all(redis, user_id)
            await self.db.commit()

    async def revoke_others(self, user_id: int, sid: str, redis, factor_epoch: int = 0) -> None:
        from app.services.token_service import TokenService

        user = await self.db.scalar(
            select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
        )
        if user is None or not user.is_active or user.is_bot or user.factor_session_epoch != factor_epoch:
            raise HTTPException(401, "Invalid token")
        user.auth_epoch += 1
        await self.db.flush()
        await TokenService().revoke_others(user_id, sid, redis)
        await self.db.commit()

    async def generate_invite(self, admin_user_id: int) -> dict:
        invite = await InviteService(self.db).create(admin_user_id)
        return {"code": invite.code}
