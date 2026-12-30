"""Authenticated password change rate-limit contract with synthetic counters."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.core.rate_limit import limit_password_change


def test_normal_password_change_uses_both_shared_buckets():
    redis = SimpleNamespace(eval=AsyncMock(side_effect=[(1, 60), (1, 900)]))
    asyncio.run(limit_password_change(redis, 42, "192.0.2.1"))
    args = [entry.args[1:] for entry in redis.eval.await_args_list]
    assert args == [(1, "password-change:ip:192.0.2.1", 60), (1, "password-change:user:42", 900)]


@pytest.mark.parametrize("counters, expected_ttl, calls", [
    ([(31, 40)], 40, 1),
    ([(1, 60), (6, 250)], 250, 2),
])
def test_already_rate_limited_change_returns_retry_after(counters, expected_ttl, calls):
    # Pre-populated fictional counter snapshot; no password verification/attempts.
    redis = SimpleNamespace(eval=AsyncMock(side_effect=counters))
    with pytest.raises(HTTPException) as error:
        asyncio.run(limit_password_change(redis, 42, "192.0.2.1"))
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == str(expected_ttl)
    assert redis.eval.await_count == calls


def test_policy_rejection_and_rate_limit_precede_account_query():
    pytest.importorskip("pyotp")
    from app.services.auth_service import AuthService

    db = SimpleNamespace(scalar=AsyncMock())
    redis = SimpleNamespace(eval=AsyncMock(return_value=(31, 45)))
    service = AuthService(db)
    with pytest.raises(HTTPException) as invalid:
        asyncio.run(service.change_password(42, "fixture", "short", redis, sid="local-fixture", ip="192.0.2.1"))
    assert invalid.value.status_code == 422
    redis.eval.assert_not_awaited()
    db.scalar.assert_not_awaited()
    with pytest.raises(HTTPException) as limited:
        asyncio.run(service.change_password(42, "fixture", "valid-new-fixture", redis, sid="local-fixture", ip="192.0.2.1"))
    assert limited.value.status_code == 429
    db.scalar.assert_not_awaited()


def test_allowed_change_preserves_normal_service_lifecycle(monkeypatch):
    pytest.importorskip("pyotp")
    from app.services import auth_service, token_service, totp_management_service

    async def exercise():
        user = SimpleNamespace(is_active=True, is_bot=False, password_hash="old-hash",
                               auth_epoch=7, factor_session_epoch=0)
        db = SimpleNamespace(scalar=AsyncMock(return_value=user), flush=AsyncMock(), commit=AsyncMock())
        redis = SimpleNamespace(eval=AsyncMock(side_effect=[(1, 60), (1, 900)]), get=AsyncMock(return_value="1"))
        validate_old = AsyncMock(return_value=True)
        from unittest.mock import Mock
        # The operation executes its ordinary lifecycle with local fake storage
        # and a stubbed cryptographic verification (no credential probing).
        verify = Mock(return_value=True)
        hash_password = Mock(return_value="new-hash")
        monkeypatch.setattr(auth_service, "_verify_password", verify)
        monkeypatch.setattr(auth_service, "_hash_password", hash_password)
        monkeypatch.setattr(token_service, "session_active", validate_old)
        revoke = AsyncMock()
        monkeypatch.setattr(token_service, "revoke_all", revoke)
        factor = AsyncMock(return_value=False)
        monkeypatch.setattr(totp_management_service, "require_fresh_factor", factor)
        clear = AsyncMock()
        invalidate = AsyncMock()
        monkeypatch.setattr(auth_service, "RecoveryCodeRepository", lambda _db: SimpleNamespace(clear=clear))
        monkeypatch.setattr(auth_service, "PasswordRecoveryStore", lambda _redis: SimpleNamespace(invalidate=invalidate))
        await auth_service.AuthService(db).change_password(
            42, "fixture", "valid-new-fixture", redis, sid="local-fixture", ip="192.0.2.1",
        )
        assert user.password_hash == "new-hash" and user.auth_epoch == 8
        assert redis.eval.await_count == 2
        verify.assert_called_once_with("fixture", "old-hash")
        hash_password.assert_called_once_with("valid-new-fixture")
        validate_old.assert_awaited_once()
        factor.assert_awaited_once()
        clear.assert_awaited_once_with(42)
        invalidate.assert_awaited_once_with(42)
        revoke.assert_awaited_once_with(redis, 42)
        db.commit.assert_awaited_once()

    asyncio.run(exercise())
