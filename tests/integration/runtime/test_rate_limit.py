"""A counter with missing TTL cannot permanently lock out a user."""
import asyncio
import os
import uuid

import pytest
from fastapi import HTTPException


def test_atomic_limit_repairs_missing_expiry(redis_client):
    from redis.asyncio import Redis
    from app.core.rate_limit import rate_limit
    key = "qa:rate:"+uuid.uuid4().hex
    redis_client.set(key,1)

    async def exercise():
        redis = Redis.from_url(os.environ.get("REDIS_URL","redis://localhost:6379"))
        try:
            await rate_limit(redis,key,2,10)
            ttl = await redis.ttl(key)
            assert 0 < ttl <= 10
            with pytest.raises(HTTPException) as error:
                await rate_limit(redis,key,2,10)
            assert error.value.status_code == 429
            assert 0 < int(error.value.headers["Retry-After"]) <= 10
        finally:
            await redis.aclose()

    try:
        asyncio.run(exercise())
    finally:
        redis_client.delete(key)
