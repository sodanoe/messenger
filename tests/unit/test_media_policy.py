"""A broken or malicious runtime override never enlarges the hard upload ceiling."""
import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError

from app.core.config import settings
from app.services.media_policy import UPLOAD_LIMIT_KEY, effective_limit, max_upload_mb, update_upload_limit


def test_effective_limit(monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_MAX_UPLOAD_MB", 20)
    assert effective_limit(None) == 20
    assert effective_limit("1") == 1
    assert effective_limit("30") == 20
    for invalid in ("0", "", "-1", "abc", "9999999999"):
        with pytest.raises(HTTPException) as exc:
            effective_limit(invalid)
        assert exc.value.status_code == 503


def test_runtime_limit_fail_closed_and_reset(monkeypatch):
    asyncio.run(_exercise_runtime_limit(monkeypatch))


async def _exercise_runtime_limit(monkeypatch):
    monkeypatch.setattr(settings, "MEDIA_MAX_UPLOAD_MB", 20)
    redis = AsyncMock()
    redis.get.side_effect = RedisError("unavailable")
    with pytest.raises(HTTPException) as exc:
        await max_upload_mb(redis)
    assert exc.value.status_code == 503
    with pytest.raises(HTTPException) as exc:
        await update_upload_limit(redis, 21)
    assert exc.value.status_code == 422
    redis.set.assert_not_awaited()
    assert await update_upload_limit(redis, 1) == 1
    redis.set.assert_awaited_once_with(UPLOAD_LIMIT_KEY, 1)
    assert await update_upload_limit(redis, None) == 20
    redis.delete.assert_awaited_once_with(UPLOAD_LIMIT_KEY)
