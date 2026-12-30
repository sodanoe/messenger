# app/services/token_service.py
import secrets

from fastapi import HTTPException, status

from app.core.jwt import (
    JWTError,
    create_access_token,
    decode_access_token,
    decode_refresh_token,
    decode_refresh_token_with_epoch,
)
from app.services.session_store import SessionStore, refresh_key, version_key


async def session_active(redis, user_id: int, sid: str) -> bool:
    saved, generation = await redis.mget(
        refresh_key(user_id,sid), version_key(user_id)
    )
    return saved == (generation or "1")


async def active_egress_sessions(redis, pairs: tuple[tuple[int, str], ...]) -> set[tuple[int, str]]:
    """One atomic Redis read for an already closed writer authorization batch.

    Match session_active's authoritative refresh-key value comparison, including
    legacy absent/empty generation default. MGET sees expired keys as absent;
    never touch TTLs, index sessions, issue credentials, or cache a decision.
    """
    distinct = tuple(dict.fromkeys(pairs))
    if not distinct:
        return set()
    keys = [key for uid, sid in distinct for key in (refresh_key(uid, sid), version_key(uid))]
    values = await redis.mget(keys)
    if not isinstance(values, (list, tuple)) or len(values) != len(keys):
        raise RuntimeError("Invalid session authority response")
    # get_redis uses decode_responses=True. An unexpected response shape/type
    # cannot authorize any frame in the operation.
    if any(value is not None and not isinstance(value, str) for value in values):
        raise RuntimeError("Invalid session authority value")
    return {
        pair for i, pair in enumerate(distinct)
        if values[2 * i] == (values[2 * i + 1] or "1")
    }


def advance_account_session_epoch(user) -> None:
    """Advance the durable all-session floor and invalidate login challenges.

    Caller must hold the exclusive User row lock and commit this change in the
    same transaction as the account-wide security operation. Keep the existing
    signed factor_epoch name for wire compatibility. Redis still tracks
    individual session validity; do not call this for one-session or
    revoke-other-session operations that preserve the current credential.
    """
    user.auth_epoch += 1
    user.factor_session_epoch += 1


async def factor_epoch_active(user_id: int, factor_epoch: int) -> bool:
    """One indexed authoritative read, never cache a successful authorization."""
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        current = await db.scalar(select(User.factor_session_epoch).where(
            User.id == user_id, User.is_active.is_(True), User.is_bot.is_(False),
        ))
        return current is not None and current == factor_epoch


async def active_factor_epochs(user_ids: tuple[int, ...]) -> dict[int, int]:
    """One fresh indexed read for a closed egress batch, no authorization cache."""
    from sqlalchemy import Integer, any_, bindparam, select
    from sqlalchemy.dialects.postgresql import ARRAY
    from app.core.database import AsyncSessionLocal
    from app.models.user import User

    # PostgreSQL ANY keeps a single prepared statement shape for batch sizes.
    query = select(User.id, User.factor_session_epoch).where(
        User.id == any_(bindparam("uids", type_=ARRAY(Integer))),
        User.is_active.is_(True), User.is_bot.is_(False),
    )
    async with AsyncSessionLocal() as db:
        rows = await db.execute(query, {"uids": list(user_ids)})
        return dict(rows.all())


async def revoke_all(redis, user_id: int) -> None:
    from app.ws.pubsub import publish

    await SessionStore(redis).revoke_all(user_id)
    await publish(user_id, {"type": "revoke"})


class TokenService:
    """Redis-only операции с токенами. Не требует DB-сессии."""

    async def refresh(self, refresh_token: str, redis, user_agent: str | None = None) -> str:
        try:
            user_id, jti, factor_epoch = decode_refresh_token_with_epoch(refresh_token)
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

        return create_access_token(user_id, jti, factor_epoch)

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

    async def create_ws_ticket(self, user_id: int, sid: str, redis, factor_epoch: int = 0) -> str:
        ticket = secrets.token_hex(16)
        await redis.set(f"ws:ticket:{ticket}", f"{user_id}:{sid}:{factor_epoch}", ex=30)
        return ticket
