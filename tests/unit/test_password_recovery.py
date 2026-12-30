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
            await service.reset("someone","msng_reset_"+"a"*43,"newpassword123","127.0.0.1")
        self.assertEqual(redeem.exception.status_code,503)
        db.scalar.assert_not_awaited()
        db.scalars.assert_not_awaited()
        db.commit.assert_not_awaited()

    async def test_personal_generation_stores_only_digests(self):
        import hashlib
        from types import SimpleNamespace
        from unittest.mock import patch

        user = SimpleNamespace(id=42, username="member", is_active=True, is_bot=False, factor_session_epoch=0, password_hash="hash")
        db = Mock(commit=AsyncMock(), scalar=AsyncMock(return_value=None))
        service = PasswordRecoveryService(db, Mock())
        with (
            patch.object(service, "lock_users", AsyncMock(return_value={42: user})),
            patch("app.services.password_recovery_service.rate_limit", new_callable=AsyncMock),
            patch("app.services.password_recovery_service._verify_password", return_value=True),
            patch("app.services.password_recovery_service.session_active", new_callable=AsyncMock, return_value=True),
            patch("app.services.password_recovery_service.RecoveryCodeRepository") as repo,
        ):
            repo.return_value.replace = AsyncMock()
            result = await service.manage_personal(42, "sid", "test-password", generate=True)
            codes = result["codes"]
            assert len(set(codes)) == 5
            repo.return_value.replace.assert_awaited_once_with(
                42, [hashlib.sha256(code.encode("ascii")).hexdigest() for code in codes], result["expires_at"]
            )
            db.commit.assert_awaited_once()
