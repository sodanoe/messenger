"""Redis fixed-window throttling shared across workers.

The counter and expiry are atomic. Repair an old counter with missing expiry
rather than leaving a user permanently throttled after a process interruption.
"""
from fastapi import HTTPException

_WINDOW = """
local count = redis.call('INCR', KEYS[1])
local ttl = redis.call('TTL', KEYS[1])
if count == 1 or ttl < 0 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
    ttl = tonumber(ARGV[1])
end
return {count, ttl}
"""


async def rate_limit(redis, key: str, limit: int, seconds: int = 60, detail: str = "Too many requests") -> None:
    count, ttl = await redis.eval(_WINDOW, 1, key, seconds)
    if count > limit:
        raise HTTPException(429, detail, headers={"Retry-After": str(max(1, ttl))})


async def limit_password_change(redis, user_id: int, ip: str) -> None:
    """Bound normal authenticated password changes before verification/locks.

    Account and trusted request IP have independent buckets shared by workers.
    Count requests regardless of whether current-password verification succeeds.
    """
    detail = "Слишком много попыток. Повторите позже."
    await rate_limit(redis, f"password-change:ip:{ip}", 30, seconds=60, detail=detail)
    await rate_limit(redis, f"password-change:user:{user_id}", 5, seconds=900, detail=detail)
