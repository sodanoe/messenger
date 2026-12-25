import asyncio
import secrets
import string

import bcrypt
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.jwt import (
    REFRESH_TOKEN_EXPIRE_DAYS,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
)
from app.models.user import User
from app.repositories.invite_repo import InviteRepository
from app.repositories.user_repo import UserRepository


def _hash_password(plain: str) -> str:
    if len(plain.encode()) > 72:
        raise HTTPException(422, "Пароль длиннее 72 байт")
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def _verify_password(plain: str, hashed: str) -> bool:
    return len(plain.encode()) <= 72 and bcrypt.checkpw(plain.encode(), hashed.encode())


def _redis_refresh_key(user_id: int, jti: str) -> str:
    return f"refresh:{user_id}:{jti}"


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.invites = InviteRepository(db)

    def _make_tokens(self, user_id: int) -> tuple[str, str]:
        """Возвращает (access_token, refresh_token)."""
        refresh = create_refresh_token(user_id)
        return create_access_token(user_id, decode_refresh_token(refresh)[1]), refresh

    async def _store_refresh(self, redis, user_id: int, refresh_token: str) -> None:
        from jose import JWTError

        try:
            _, jti = decode_refresh_token(refresh_token)
        except JWTError:
            return
        key = _redis_refresh_key(user_id, jti)
        generation = await redis.get(f"session:version:{user_id}") or "1"
        await redis.set(key, generation, ex=REFRESH_TOKEN_EXPIRE_DAYS * 86400)

    async def check_rate_limit(self, ip: str, redis) -> None:
        """Rate limit: 5 попыток / 60 сек / IP. Бросает 429 при превышении."""
        rate_key = f"login:attempts:{ip}"

        attempts = await redis.incr(rate_key)
        if attempts == 1:
            # Первая попытка — фиксируем окно. Expire больше не трогаем.
            await redis.expire(rate_key, 60)

        if attempts > 5:
            ttl = await redis.ttl(rate_key)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Слишком много попыток. Повторите через {ttl} сек.",
                headers={"Retry-After": str(ttl)} if ttl > 0 else None,
            )

    async def register(
        self, username: str, password: str, invite_code: str, redis
    ) -> tuple[str, str]:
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
        try:
            user = await self.users.create(username, pw_hash)
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "Username already taken")
        await self.invites.mark_used(invite, user.id)
        await self.db.commit()

        access, refresh = self._make_tokens(user.id)
        await self._store_refresh(redis, user.id, refresh)
        return access, refresh

    async def login(self, username: str, password: str, redis) -> tuple[str, str]:
        user = await self.db.scalar(
            select(User).where(User.username == username).with_for_update(read=True)
        )
        loop = asyncio.get_running_loop()
        ok = (
            await loop.run_in_executor(
                None, _verify_password, password, user.password_hash
            )
            if user
            else False
        )
        if not user or not ok:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
            )

        access, refresh = self._make_tokens(user.id)
        await self._store_refresh(redis, user.id, refresh)
        return access, refresh

    async def change_password(self, user_id: int, old: str, new: str, redis) -> None:
        from app.services.token_service import revoke_all

        user = await self.db.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not user or not await asyncio.to_thread(
            _verify_password, old, user.password_hash
        ):
            raise HTTPException(400, "Неверный текущий пароль")
        user.password_hash = await asyncio.to_thread(_hash_password, new)
        await self.db.flush()
        # Логин берёт разделяемую блокировку этой строки до выдачи сессии.
        await revoke_all(redis, user_id)
        await self.db.commit()

    async def generate_invite(self, admin_user_id: int) -> dict:
        alphabet = string.ascii_letters + string.digits
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        invite = await self.invites.create(code, admin_user_id)
        await self.db.commit()
        return {"code": invite.code}
