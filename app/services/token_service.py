# app/services/token_service.py
import secrets

from fastapi import HTTPException, status

from app.core.jwt import (
    JWTError,
    create_access_token,
    decode_access_token,
    decode_refresh_token,
)
from app.services.session_store import SessionStore, refresh_key, version_key


async def session_active(redis, user_id: int, sid: str) -> bool:
    saved, generation = await redis.mget(
        refresh_key(user_id,sid), version_key(user_id)
    )
    return saved == (generation or "1")


async def revoke_all(redis, user_id: int) -> None:
    from app.ws.pubsub import publish

    await SessionStore(redis).revoke_all(user_id)
    await publish(user_id, {"type": "revoke"})


class TokenService:
    """Redis-only операции с токенами. Не требует DB-сессии."""

    async def refresh(self, refresh_token: str, redis, user_agent: str | None = None) -> str:
        try:
            user_id, jti = decode_refresh_token(refresh_token)
        except JWTError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token",
            )

        if not await SessionStore(redis).touch(user_id,jti,user_agent):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token revoked",
            )

        return create_access_token(user_id, jti)

    async def logout(
        self, refresh_token: str | None, redis, access_token: str | None = None
    ) -> None:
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
            await SessionStore(redis).revoke_one(user_id,sid)
            await publish(user_id, {"type": "revoke", "sid": sid})

    async def revoke_session(self,user_id: int,current: str,target: str,redis) -> None:
        from app.ws.pubsub import publish
        if not await SessionStore(redis).revoke_one(user_id,target,current):
            raise HTTPException(401,"Invalid token")
        await publish(user_id,{"type":"revoke","sid":target})

    async def revoke_others(self,user_id: int,current: str,redis) -> None:
        from app.ws.pubsub import publish
        if not await SessionStore(redis).revoke_others(user_id,current):
            raise HTTPException(401,"Invalid token")
        await publish(user_id,{"type":"revoke","except_sid":current})

    async def create_ws_ticket(self, user_id: int, sid: str, redis) -> str:
        ticket = secrets.token_hex(16)
        await redis.set(f"ws:ticket:{ticket}", f"{user_id}:{sid}", ex=30)
        return ticket
