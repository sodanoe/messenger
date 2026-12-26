"""Shared upload ceiling: runtime override can only tighten the operator limit."""
from fastapi import HTTPException
from redis.exceptions import RedisError

from app.core.config import settings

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


async def update_upload_limit(redis, value: int | None) -> int:
    hard = effective_limit(None)
    if value is not None and not 1 <= value <= hard:
        raise HTTPException(422, "Upload limit exceeds the installation maximum")
    try:
        if value is None:
            await redis.delete(UPLOAD_LIMIT_KEY)
            return hard
        await redis.set(UPLOAD_LIMIT_KEY, value)
        return value
    except RedisError:
        raise HTTPException(503, "Upload policy unavailable") from None
