"""Shared upload ceiling: runtime override can only tighten the operator limit."""
from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.admin_audit import audit

UPLOAD_LIMIT_KEY = "admin:media:max_upload_mb"


def effective_limit(raw: str | None) -> int:
    hard = settings.MEDIA_MAX_UPLOAD_MB
    if type(hard) is not int or hard < 1:
        raise HTTPException(503, "Upload policy unavailable")
    if raw is None:
        return hard
    try:
        # Redis values are strings. Bound input even if a corrupted restore
        # bypassed validation, and never raise the administrator's ceiling.
        if not raw.isascii() or not raw.isdigit() or len(raw) > 9:
            raise ValueError
        value = int(raw)
        if value < 1:
            raise ValueError
        return min(value, hard)
    except (AttributeError, ValueError):
        raise HTTPException(503, "Upload policy unavailable") from None


async def max_upload_mb(redis) -> int:
    try:
        return effective_limit(await redis.get(UPLOAD_LIMIT_KEY))
    except RedisError:
        raise HTTPException(503, "Upload policy unavailable") from None


def validated_upload_limit(value: int | None) -> int:
    hard = effective_limit(None)
    if value is not None and not 1 <= value <= hard:
        raise HTTPException(422, "Upload limit exceeds the installation maximum")
    return hard if value is None else value


async def update_upload_limit(redis, value: int | None) -> int:
    limit = validated_upload_limit(value)
    try:
        if value is None:
            await redis.delete(UPLOAD_LIMIT_KEY)
        else:
            await redis.set(UPLOAD_LIMIT_KEY, value)
        return limit
    except RedisError:
        raise HTTPException(503, "Upload policy unavailable") from None


async def apply_overrides(db: AsyncSession, redis, actor_id: int, changes: dict[str, int | None]) -> None:
    """Serialize writers across workers. Flush SQL first and compensate a failed commit."""
    if not changes:
        return
    try:
        async with redis.lock("admin:settings:write", timeout=30, blocking_timeout=3) as lock:
            previous = dict(zip(changes, await redis.mget(*changes)))
            if all(previous[key] == (None if value is None else str(value)) for key, value in changes.items()):
                return
            if UPLOAD_LIMIT_KEY in changes:
                value = changes[UPLOAD_LIMIT_KEY]
                audit(db, actor_id, "storage.reset" if value is None else "storage.limit", 0, max_upload_mb=value)
            else:
                audit(db, actor_id, "media.update", 0)
            await db.flush()
            if UPLOAD_LIMIT_KEY in changes:
                await update_upload_limit(redis, changes[UPLOAD_LIMIT_KEY])
            else:
                await redis.mset(changes)
            try:
                await db.commit()
            except Exception:
                if await lock.owned():
                    async with redis.pipeline(transaction=True) as pipe:
                        for key, old in previous.items():
                            if old is None:
                                pipe.delete(key)
                            else:
                                pipe.set(key, old)
                        await pipe.execute()
                raise
    except RedisError:
        raise HTTPException(503, "Media settings unavailable") from None
