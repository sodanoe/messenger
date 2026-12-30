"""Normal account security lifecycle maintains one durable all-session floor."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest


def account(*, uid=42, username="member", active=True):
    return SimpleNamespace(
        id=uid, username=username, is_active=active, is_bot=False, is_admin=False,
        password_hash="synthetic-old-hash", auth_epoch=7, factor_session_epoch=3,
        deactivated_at=None,
    )


def normal_commit(db, user, *, auth_epoch=8, session_epoch=4):
    async def verify():
        assert user.auth_epoch == auth_epoch
        assert user.factor_session_epoch == session_epoch

    db.commit.side_effect = verify


@pytest.mark.parametrize("mfa", [False, True])
def test_password_change_advances_durable_session_floor(mfa):
    from app.services.auth_service import AuthService

    async def exercise():
        user = account()
        db = Mock(scalar=AsyncMock(return_value=user), flush=AsyncMock(), commit=AsyncMock())
        normal_commit(db, user)
        redis = Mock(get=AsyncMock(return_value="generation"), eval=AsyncMock(return_value=[1, 60]))
        with (
            patch("app.services.auth_service._verify_password", return_value=True),
            patch("app.services.auth_service._hash_password", return_value="new-hash"),
            patch("app.services.auth_service.RecoveryCodeRepository") as repo,
            patch("app.services.auth_service.PasswordRecoveryStore") as recovery,
            patch("app.services.auth_service.SessionStore") as sessions,
            patch("app.services.token_service.revoke_all", AsyncMock()) as revoke,
            patch("app.services.token_service.session_active", AsyncMock(return_value=True)),
            patch("app.services.totp_management_service.require_fresh_factor", AsyncMock(return_value=mfa)),
            patch("app.ws.pubsub.publish", AsyncMock()) as publish,
        ):
            repo.return_value.clear = AsyncMock()
            recovery.return_value.invalidate = AsyncMock()
            sessions.return_value.revoke_all_if_current = AsyncMock(return_value=True)
            await AuthService(db).change_password(
                user.id, "old-password", "new-password", redis, sid="current-session",
                ip="unknown", factor_epoch=3,
            )
            assert user.password_hash == "new-hash"
            assert "FOR UPDATE" in str(db.scalar.await_args.args[0])
            db.flush.assert_awaited_once()
            db.commit.assert_awaited_once()
            if mfa:
                sessions.return_value.revoke_all_if_current.assert_awaited_once_with(
                    user.id, "generation", "current-session",
                )
                publish.assert_awaited_once()
                revoke.assert_not_awaited()
            else:
                revoke.assert_awaited_once_with(redis, user.id)
                sessions.return_value.revoke_all_if_current.assert_not_awaited()

    asyncio.run(exercise())


def test_personal_password_recovery_advances_session_floor():
    from app.services.password_recovery_service import PasswordRecoveryService

    async def exercise():
        user = account()
        db = Mock(flush=AsyncMock(), commit=AsyncMock())
        normal_commit(db, user)
        service = PasswordRecoveryService(db, Mock())
        with (
            patch.object(service, "lock_users", AsyncMock(return_value={user.id: user})),
            patch.object(service.store, "invalidate", AsyncMock()) as invalidate,
            patch("app.services.password_recovery_service._hash_password", return_value="new-hash"),
            patch("app.services.password_recovery_service.RecoveryCodeRepository") as repo,
            patch("app.services.password_recovery_service.revoke_all", AsyncMock()) as revoke,
            patch("app.services.password_recovery_service.publish", AsyncMock()),
        ):
            repo.return_value.contains = AsyncMock(return_value=True)
            repo.return_value.clear = AsyncMock()
            await service.reset_personal(user.id, user.username, "synthetic-personal-code", "new-password")
            assert user.password_hash == "new-hash" and user.recovery_used_at is not None
            repo.return_value.clear.assert_awaited_once_with(user.id)
            invalidate.assert_awaited_once_with(user.id)
            revoke.assert_awaited_once_with(service.redis, user.id)
            db.commit.assert_awaited_once()

    asyncio.run(exercise())


def test_admin_assisted_password_recovery_advances_only_target_floor():
    from app.core.config import settings
    from app.services.password_recovery_service import PasswordRecoveryService
    from app.services.password_recovery_store import RecoveryRecord, password_fingerprint, recovery_digest

    async def exercise():
        target = account()
        issuer = account(uid=1, username=settings.ADMIN_USERNAME)
        code = "synthetic-recovery-code"
        record = RecoveryRecord(issuer.id, "epoch", recovery_digest(code),
                                password_fingerprint(target.password_hash),
                                password_fingerprint(issuer.password_hash), "synthetic-record")
        db = Mock(scalar=AsyncMock(return_value=target.id), flush=AsyncMock(), commit=AsyncMock())
        normal_commit(db, target)
        service = PasswordRecoveryService(db, Mock())
        with (
            patch.object(service, "lock_users", AsyncMock(return_value={target.id: target, issuer.id: issuer})),
            patch.object(service.store, "get", AsyncMock(return_value=record)),
            patch.object(service.store, "current", AsyncMock(return_value=True)),
            patch.object(service.store, "consume", AsyncMock(return_value=True)),
            patch("app.services.password_recovery_service.rate_limit", AsyncMock()),
            patch("app.services.password_recovery_service._hash_password", return_value="new-hash"),
            patch("app.services.password_recovery_service.RecoveryCodeRepository") as repo,
            patch("app.services.password_recovery_service.revoke_all", AsyncMock()) as revoke,
            patch("app.services.password_recovery_service.publish", AsyncMock()),
        ):
            repo.return_value.clear = AsyncMock()
            await service.reset(target.username, code, "new-password", "unknown")
            assert target.password_hash == "new-hash"
            assert issuer.auth_epoch == 7 and issuer.factor_session_epoch == 3
            revoke.assert_awaited_once_with(service.redis, target.id)
            db.commit.assert_awaited_once()

    asyncio.run(exercise())


def test_admin_all_session_revoke_advances_target_floor():
    from app.core.config import settings
    from app.services.admin_user_service import AdminUserService

    async def exercise():
        target = account()
        admin = account(uid=1, username=settings.ADMIN_USERNAME)
        db = Mock(scalar=AsyncMock(return_value=target), flush=AsyncMock(), commit=AsyncMock())
        normal_commit(db, target)
        with (
            patch("app.services.admin_user_service.get_redis"),
            patch("app.services.admin_user_service.PasswordRecoveryStore") as recovery,
            patch("app.services.admin_user_service.revoke_all", AsyncMock()) as revoke,
        ):
            recovery.return_value.invalidate = AsyncMock()
            await AdminUserService(db).revoke_sessions(target.id, admin)
            assert admin.auth_epoch == 7 and admin.factor_session_epoch == 3
            revoke.assert_awaited_once()
            db.commit.assert_awaited_once()
            assert db.add.call_args.args[0].action == "user.revoke_sessions"

    asyncio.run(exercise())


@pytest.mark.parametrize("active", [False, True])
def test_access_status_transition_advances_human_session_floor(active):
    from app.services.admin_user_service import AdminUserService

    async def exercise():
        target = account(active=not active)
        db = Mock(scalar=AsyncMock(side_effect=[target, None]), scalars=AsyncMock(return_value=[]),
                  flush=AsyncMock(), commit=AsyncMock())
        normal_commit(db, target)
        with (
            patch("app.services.admin_user_service.DeliveryRepo") as delivery,
            patch("app.services.admin_user_service.MemberRepo") as members,
            patch("app.services.admin_user_service.ContactRepository") as contacts,
            patch("app.services.admin_user_service.get_redis"),
            patch("app.services.admin_user_service.RecoveryCodeRepository") as repo,
            patch("app.services.admin_user_service.PasswordRecoveryStore") as recovery,
            patch("app.services.admin_user_service.revoke_all", AsyncMock()) as revoke,
            patch("app.services.admin_user_service.publish_to_many", AsyncMock()),
        ):
            delivery.return_value.account_chat_ids = AsyncMock(return_value=set())
            members.return_value.last_admin_group = AsyncMock(return_value=None)
            contacts.return_value.mutual_ids = AsyncMock(return_value=[])
            repo.return_value.clear = AsyncMock()
            recovery.return_value.invalidate = AsyncMock()
            result = await AdminUserService(db).set_active(target.id, active, 1)
            assert result["is_active"] == active
            if active:
                revoke.assert_not_awaited()
            else:
                revoke.assert_awaited_once()
            db.commit.assert_awaited_once()

    asyncio.run(exercise())


def test_revoke_other_sessions_preserves_current_durable_floor():
    from app.services.auth_service import AuthService

    async def exercise():
        user = account()
        db = Mock(scalar=AsyncMock(return_value=user), flush=AsyncMock(), commit=AsyncMock())
        normal_commit(db, user, auth_epoch=8, session_epoch=3)
        redis = Mock()
        with patch("app.services.token_service.TokenService.revoke_others", AsyncMock()) as revoke:
            await AuthService(db).revoke_others(user.id, "current-session", redis, factor_epoch=3)
            revoke.assert_awaited_once_with(user.id, "current-session", redis)
            db.commit.assert_awaited_once()

    asyncio.run(exercise())
