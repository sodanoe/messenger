"""Offline checks for recovery-only proof, state binding and durable mutation order."""
from datetime import timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pyotp
from fastapi import HTTPException

from app.crypto.totp import backup_digest, encrypt_seed
from app.models.totp import TotpAudit, TotpCredential
from app.schemas.totp import TotpRecoveryChallenge
from app.services.totp_login_service import TotpLoginService, now, ticket_digest
from app.services.totp_management_service import TotpManagementService, pending_matches, require_fresh_factor
from tests.unit.test_totp_login_core import RAW, SEED, state


def pending(purpose="recovery"):
    user, ticket, credential = state()
    candidate = str(uuid4())
    row = SimpleNamespace(
        user_id=user.id, digest=ticket_digest(RAW), purpose=purpose, sid=None if purpose == "recovery" else "sid",
        old_id=credential.credential_id, old_revision=credential.revision,
        recovery_digest=backup_digest(user.id, credential.credential_id, "msng_2fa_" + "Z" * 22) if purpose == "recovery" else None,
        password_fingerprint=ticket.password_fingerprint, auth_epoch=user.auth_epoch, role="member",
        session_generation="1", audience="v1", candidate_id=candidate, ciphertext=encrypt_seed(user.id, candidate, SEED),
        backup_digests=[backup_digest(user.id, candidate, "msng_2fa_" + "A" * 22)],
        expires_at=now() + timedelta(minutes=5), failed_attempts=0,
    )
    return user, credential, row


class ManagementTests(IsolatedAsyncioTestCase):
    async def test_last_backup_returns_recovery_proof_without_session_or_consume(self):
        service = TotpLoginService(Mock(commit=AsyncMock()), Mock(eval=AsyncMock(return_value=(1, 60)), get=AsyncMock(return_value=None)))
        user, ticket, credential = state()
        ticket.expires_at = now() + timedelta(minutes=5)
        expected = TotpRecoveryChallenge(setup_ticket=RAW, purpose="recovery", expires_in=600, seed=SEED, backup_codes=["dummy"])
        with (
            patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))),
            patch("app.services.totp_management_service.is_last_backup", AsyncMock(return_value="digest")),
            patch("app.services.totp_management_service.TotpManagementService.prepare_recovery", AsyncMock(return_value=expected)),
            patch.object(service, "_verify_factor", AsyncMock()) as consume,
            patch.object(service, "_issue_verified", AsyncMock()) as issue,
        ):
            result = await service.complete(RAW, "backup", "msng_2fa_" + "Z" * 22, "ip", "v1", None)
        assert result == expected and "access_token" not in result.model_dump()
        consume.assert_not_awaited()
        issue.assert_not_awaited()

    async def test_recovery_prepare_does_not_consume_old_digest(self):
        user, ticket, credential = state()
        db = Mock(execute=AsyncMock(), commit=AsyncMock())
        service = TotpManagementService(db, Mock())
        response = await service.prepare_recovery(user, credential, ticket, "digest")
        assert response.recovery_required and response.purpose == "recovery" and ticket.state == "cancelled"
        assert len(set(response.backup_codes)) == 10
        assert response.seed
        db.commit.assert_awaited_once()
        insert = db.execute.await_args.args[0]
        assert "INSERT INTO totp_pending" in str(insert)
        params = insert.compile().params
        assert response.setup_ticket not in params.values()
        assert response.seed not in params.values()
        assert params["recovery_digest"] == "digest"
        assert set(response.backup_codes).isdisjoint(params["backup_digests"])

    async def test_confirm_recovery_revokes_before_commit_replaces_factor_and_consumes_proof(self):
        user, credential, row = pending()
        steps = []

        async def revoke(uid, generation, sid):
            assert uid == user.id and generation == "1" and sid is None
            steps.append("revoke")
            return True

        async def commit():
            steps.append("commit")

        db = Mock(commit=AsyncMock(side_effect=commit), flush=AsyncMock(), delete=AsyncMock(),
                  execute=AsyncMock(), scalar=AsyncMock(return_value=row.recovery_digest))
        service = TotpManagementService(db, Mock(eval=AsyncMock(return_value=(1, 60))))
        service.sessions.revoke_all_if_current = AsyncMock(side_effect=revoke)
        with (
            patch.object(service, "_pending_locked", AsyncMock(return_value=(user, credential, row, "1"))),
            patch("app.services.totp_management_service.backup_count", AsyncMock(return_value=1)),
            patch("app.services.totp_management_service.publish", AsyncMock()),
        ):
            await service.confirm(RAW, pyotp.TOTP(SEED).now(), "v1", "ip")
        assert steps == ["revoke", "commit"]
        db.delete.assert_awaited_once_with(credential)
        added = [call.args[0] for call in db.add.call_args_list]
        factor = next(a for a in added if isinstance(a, TotpCredential))
        assert factor.credential_id == row.candidate_id and factor.last_step >= 0
        assert any(isinstance(a, TotpAudit) and a.action == "recovery_replaced" for a in added)
        assert user.auth_epoch == 8

    async def test_recovery_bad_new_otp_never_changes_factor(self):
        user, credential, row = pending()
        db = Mock(commit=AsyncMock(), flush=AsyncMock(), delete=AsyncMock(),
                  execute=AsyncMock(), scalar=AsyncMock(return_value=row.recovery_digest))
        service = TotpManagementService(db, Mock(eval=AsyncMock(return_value=(1, 60))))
        service.sessions.revoke_all_if_current = AsyncMock()
        with (
            patch.object(service, "_pending_locked", AsyncMock(return_value=(user, credential, row, "1"))),
            patch("app.services.totp_management_service.backup_count", AsyncMock(return_value=1)),
            self.assertRaises(HTTPException) as error,
        ):
            await service.confirm(RAW, "bad", "v1", "ip")
        assert error.exception.status_code == 401
        assert row.failed_attempts == 1
        db.commit.assert_awaited_once()
        db.delete.assert_not_awaited()
        service.sessions.revoke_all_if_current.assert_not_awaited()

    async def test_stale_session_cas_never_commits_factor_change(self):
        user, credential, row = pending()
        db = Mock(commit=AsyncMock(), flush=AsyncMock(), delete=AsyncMock(),
                  execute=AsyncMock(), scalar=AsyncMock(return_value=row.recovery_digest))
        service = TotpManagementService(db, Mock(eval=AsyncMock(return_value=(1, 60))))
        service.sessions.revoke_all_if_current = AsyncMock(return_value=False)
        with (
            patch.object(service, "_pending_locked", AsyncMock(return_value=(user, credential, row, "1"))),
            patch("app.services.totp_management_service.backup_count", AsyncMock(return_value=1)),
            self.assertRaises(HTTPException) as error,
        ):
            await service.confirm(RAW, pyotp.TOTP(SEED).now(), "v1", "ip")
        assert error.exception.status_code == 401
        db.commit.assert_not_awaited()

    async def test_recovery_disable_requires_explicit_action_and_revokes(self):
        user, credential, row = pending()
        db = Mock(commit=AsyncMock(), flush=AsyncMock(), delete=AsyncMock(),
                  execute=AsyncMock(), scalar=AsyncMock(return_value=row.recovery_digest))
        service = TotpManagementService(db, Mock(eval=AsyncMock(return_value=(1, 60))))
        service.sessions.revoke_all_if_current = AsyncMock(return_value=True)
        with (
            patch.object(service, "_pending_locked", AsyncMock(return_value=(user, credential, row, "1"))),
            patch("app.services.totp_management_service.backup_count", AsyncMock(return_value=1)),
            patch("app.services.totp_management_service.publish", AsyncMock()),
        ):
            await service.confirm(RAW, None, "v1", "ip", action="disable")
        db.delete.assert_awaited_once_with(credential)
        assert db.add.call_args.args[0].action == "recovery_disabled"
        db.add_all.assert_not_called()
        service.sessions.revoke_all_if_current.assert_awaited_once_with(user.id, "1", None)

    async def test_enabled_factor_required_for_password_gated_action(self):
        user, _, credential = state()
        db = Mock(scalar=AsyncMock(return_value=credential))
        with self.assertRaises(HTTPException) as error:
            await require_fresh_factor(db, Mock(), user, None, None, "ip")
        assert error.exception.status_code == 403
        db.scalar.return_value = None
        assert not await require_fresh_factor(db, Mock(), user, None, None, "ip")

    async def test_enrollment_switch_off_no_pending_commit(self):
        user, _, _ = state()
        db = Mock(commit=AsyncMock())
        service = TotpManagementService(db, Mock())
        with (
            patch.object(service, "_authenticate", AsyncMock(return_value=(user, None, "1"))),
            patch("app.services.totp_management_service.settings.TOTP_ENROLLMENT_ENABLED", False),
            self.assertRaises(HTTPException) as error,
        ):
            await service.prepare(user.id, "sid", "password", None, None, "enable", "v1", "ip")
        assert error.exception.status_code == 403
        db.commit.assert_not_awaited()


def test_recovery_proof_fails_on_stale_epoch_role_password_generation_or_sid():
    user, credential, row = pending()
    assert pending_matches(row, user, credential, row.digest, "v1", "1", None)
    for target, key, val in (
        ("user", "auth_epoch", 123), ("user", "password_hash", "rotated"), ("user", "is_admin", True),
        ("credential", "revision", "rotated"), ("row", "sid", "unexpected"),
        ("row", "failed_attempts", 5), ("row", "expires_at", now() - timedelta(seconds=1)),
    ):
        user, credential, row = pending()
        setattr({"user": user, "credential": credential, "row": row}[target], key, val)
        assert not pending_matches(row, user, credential, row.digest, "v1", "1", None)
    user, credential, row = pending()
    assert not pending_matches(row, user, credential, row.digest, "legacy", "1", None)
    assert not pending_matches(row, user, credential, row.digest, "v1", "new", None)


class OwnerRecoveryTests(IsolatedAsyncioTestCase):
    async def test_only_owner_locked_and_password_rotated(self):
        import bcrypt
        from app.scripts.reset_owner_totp import reset_owner_factor
        user, _, credential = state()
        from app.core.config import settings
        user.username = settings.ADMIN_USERNAME
        db = Mock(scalar=AsyncMock(side_effect=[user, credential]), delete=AsyncMock(), execute=AsyncMock(),
                  flush=AsyncMock(), commit=AsyncMock())
        with (
            patch("app.scripts.reset_owner_totp.RecoveryCodeRepository") as repo,
            patch("app.scripts.reset_owner_totp.PasswordRecoveryStore") as store,
            patch("app.scripts.reset_owner_totp.revoke_all", AsyncMock()) as revoke,
        ):
            repo.return_value.clear = AsyncMock()
            store.return_value.invalidate = AsyncMock()
            await reset_owner_factor(db, Mock(), "new-password")
        assert "FOR UPDATE" in str(db.scalar.await_args_list[0].args[0])
        assert bcrypt.checkpw(b"new-password", user.password_hash.encode())
        assert user.auth_epoch == 8
        db.delete.assert_awaited_once_with(credential)
        assert {call.args[0].action for call in db.add.call_args_list} == {"owner_reset", "user.mfa_owner_recover"}
        revoke.assert_awaited_once()
        db.commit.assert_awaited_once()

    async def test_cli_rejects_non_tty(self):
        from app.scripts.reset_owner_totp import main
        with patch("sys.stdin.isatty", return_value=False), self.assertRaises(SystemExit):
            main()


def test_recovery_proof_never_authorizes_an_ordinary_auth_token():
    from app.core.jwt import decode_access_token, decode_refresh_token, JWTError
    import pytest
    for decoder in (decode_access_token, decode_refresh_token):
        with pytest.raises(JWTError):
            decoder(RAW)


class CommitFailureTests(IsolatedAsyncioTestCase):
    async def test_recovery_commit_failure_never_publishes_success(self):
        user, credential, row = pending()
        db = Mock(commit=AsyncMock(side_effect=RuntimeError("commit failed")),
                  flush=AsyncMock(), delete=AsyncMock(), execute=AsyncMock(),
                  scalar=AsyncMock(return_value=row.recovery_digest))
        service = TotpManagementService(db, Mock(eval=AsyncMock(return_value=(1, 60))))
        service.sessions.revoke_all_if_current = AsyncMock(return_value=True)
        with (
            patch.object(service, "_pending_locked", AsyncMock(return_value=(user, credential, row, "1"))),
            patch("app.services.totp_management_service.backup_count", AsyncMock(return_value=1)),
            patch("app.services.totp_management_service.publish", AsyncMock()) as publish,
            self.assertRaises(RuntimeError),
        ):
            await service.confirm(RAW, pyotp.TOTP(SEED).now(), "v1", "ip")
        service.sessions.revoke_all_if_current.assert_awaited_once()
        publish.assert_not_awaited()
