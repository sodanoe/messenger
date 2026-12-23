# app/services/token_service.py
import secrets

from fastapi import HTTPException, status

from app.core.jwt import (
    create_access_token,
    decode_access_token,
    decode_refresh_token,
)
from app.services.auth_service import _redis_refresh_key


async def session_active(redis, user_id: int, sid: str) -> bool:
    saved, generation = await redis.mget(
        _redis_refresh_key(user_id, sid), f"session:version:{user_id}"
    )
    return saved == (generation or "1")


async def revoke_all(redis, user_id: int) -> None:
    from app.ws.pubsub import publish

    await redis.set(f"session:version:{user_id}", secrets.token_hex(16))
    await publish(user_id, {"type": "revoke"})


class TokenService:
    """Redis-only операции с токенами. Не требует DB-сессии."""

    async def refresh(self, refresh_token: str, redis) -> str:
        from jose import JWTError

        try:
            user_id, jti = decode_refresh_token(refresh_token)
        except JWTError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token",
            )

        if not await session_active(redis, user_id, jti):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token revoked",
            )

        return create_access_token(user_id, jti)

    async def logout(
        self, refresh_token: str | None, redis, access_token: str | None = None
    ) -> None:
        from jose import JWTError

        from app.ws.pubsub import publish

        sessions = set()
        for token, decode in (
            (refresh_token, decode_refresh_token),
            (access_token, decode_access_token),
        ):
            if not token:
                continue
            try:
                sessions.add(decode(token))
            except JWTError:
                continue
        for user_id, sid in sessions:
            await redis.delete(_redis_refresh_key(user_id, sid))
            await publish(user_id, {"type": "revoke", "sid": sid})

    async def create_ws_ticket(self, user_id: int, sid: str, redis) -> str:
        ticket = secrets.token_hex(16)
        await redis.set(f"ws:ticket:{ticket}", f"{user_id}:{sid}", ex=30)
        return ticket
