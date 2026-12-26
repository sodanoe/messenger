"""Recovery fails closed if Redis cannot authenticate or consume a code."""
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.services.password_recovery_service import PasswordRecoveryService


class PasswordRecoveryUnavailableTests(IsolatedAsyncioTestCase):
    async def test_unavailable_redis_never_mutates_database(self):
        redis = Mock(eval=AsyncMock(side_effect=RedisError("unavailable")))
        db = Mock(scalar=AsyncMock(),scalars=AsyncMock(),commit=AsyncMock())
        service = PasswordRecoveryService(db,redis)
        with self.assertRaises(HTTPException) as issue:
            await service.issue(1,"sid",2,"test-password")
        self.assertEqual(issue.exception.status_code,503)
        with self.assertRaises(HTTPException) as redeem:
            await service.reset("someone","msng_reset_"+"a"*43,"newpassword","127.0.0.1")
        self.assertEqual(redeem.exception.status_code,503)
        db.scalar.assert_not_awaited()
        db.scalars.assert_not_awaited()
        db.commit.assert_not_awaited()
