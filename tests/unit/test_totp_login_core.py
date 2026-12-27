"""Offline algorithm/state/transaction tests; real two-worker gate is opt-in local QA."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pyotp
from cryptography.exceptions import InvalidTag
from fastapi import HTTPException
from redis.exceptions import ConnectionError

from app.crypto.totp import backup_digest, decrypt_seed, encrypt_seed
from app.services.password_recovery_store import password_fingerprint
from app.services.totp_login_service import TotpLoginService, match_step, ticket_digest, valid_state
from app.services.auth_service import AuthService
from app.schemas.totp import TotpChallenge

SEED = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
CID = "313e2f80-8c37-46ea-a9e1-0dfc54fb2001"
RAW = "A" * 43
AT = datetime(2026, 12, 27, tzinfo=timezone.utc)


def state():
    user = SimpleNamespace(id=42, username="qa", is_admin=False, is_active=True, is_bot=False,
                           password_hash="dummy", auth_epoch=7, factor_session_epoch=0)
    credential = SimpleNamespace(user_id=42, credential_id=CID, revision=str(uuid4()),
                                 ciphertext=encrypt_seed(42, CID, SEED), last_step=0)
    ticket = SimpleNamespace(user_id=42, digest=ticket_digest(RAW), credential_id=CID,
                             revision=credential.revision, auth_epoch=7, role="member",
                             password_fingerprint=password_fingerprint("dummy"), audience="v1",
                             session_generation="1", state="pending", expires_at=AT + timedelta(minutes=5),
                             failed_attempts=0, issued_sid=None)
    return user, ticket, credential


def test_rfc_vectors_and_strict_window():
    # RFC 6238 Appendix B, SHA1 8-digit vectors; production 6 digits are
    # their last six digits by HOTP decimal truncation.
    vectors = [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
               (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130")]
    for stamp, value in vectors:
        at = datetime.fromtimestamp(stamp, timezone.utc)
        assert pyotp.TOTP(SEED, digits=8).at(at) == value
        assert match_step(SEED, value[-6:], at, -1) == stamp // 30
    otp = pyotp.TOTP(SEED)
    current = otp.at(AT)
    step = otp.timecode(AT)
    assert match_step(SEED, current, AT, step - 1) == step
    assert match_step(SEED, current, AT, step) is None
    assert match_step(SEED, current, AT - timedelta(seconds=30), step) is None
    for offset in (-1, 1):
        assert match_step(SEED, otp.at(AT, counter_offset=offset), AT, step - 2) == step + offset
    for offset in (-2, 2):
        assert match_step(SEED, otp.at(AT, counter_offset=offset), AT, step - 3) is None
    assert match_step(SEED, current.translate(str.maketrans("0123456789", "０１２３４５６７８９")), AT, -1) is None
    assert match_step(SEED, current + " ", AT, -1) is None
    with patch("app.services.totp_login_service.pyotp.TOTP.at", return_value="000000"):
        assert match_step(SEED, "000000", AT, -1) is None


def test_cipher_and_backup_domain_separation():
    cipher = encrypt_seed(42, CID, SEED)
    assert cipher != encrypt_seed(42, CID, SEED)
    assert decrypt_seed(42, CID, cipher) == SEED
    for uid, cred in ((43, CID), (42, str(uuid4()))):
        try:
            decrypt_seed(uid, cred, cipher)
        except InvalidTag:
            pass
        else:
            raise AssertionError("ciphertext replay across account/credential")
    code = "msng_2fa_" + "A" * 22
    assert backup_digest(42, CID, code) != backup_digest(43, CID, code)
    assert backup_digest(42, CID, code) != backup_digest(42, str(uuid4()), code)
    assert backup_digest(42, CID, "msng_saved_" + "A" * 43) is None
    assert backup_digest(42, CID, "000001") is None
    assert ticket_digest("invalid") is None


def test_state_binds_all_auth_invariants():
    changes = (
        ("user", "is_active", False), ("user", "is_bot", True), ("user", "auth_epoch", 8),
        ("user", "is_admin", True), ("user", "password_hash", "changed"),
        ("credential", "revision", "other"), ("credential", "credential_id", str(uuid4())),
        ("ticket", "audience", "legacy"), ("ticket", "session_generation", "2"),
        ("ticket", "expires_at", AT), ("ticket", "state", "cancelled"),
        ("ticket", "failed_attempts", 5),
    )
    user, ticket, credential = state()
    assert valid_state(ticket, credential, user, ticket.digest, "v1", "1", "pending", AT)
    for target, attr, value in changes:
        user, ticket, credential = state()
        setattr({"user": user, "ticket": ticket, "credential": credential}[target], attr, value)
        assert not valid_state(ticket, credential, user, ticket_digest(RAW), "v1", "1", "pending", AT), (target, attr)


class TransactionTests(IsolatedAsyncioTestCase):
    def service(self):
        db = Mock(commit=AsyncMock(), scalar=AsyncMock(), execute=AsyncMock())
        redis = Mock(eval=AsyncMock(return_value=(1, 60)), get=AsyncMock(return_value=None))
        service = TotpLoginService(db, redis)
        service.sessions.issue = AsyncMock(return_value=True)
        service.sessions.revoke_one = AsyncMock(return_value=True)
        return service, db, redis

    async def test_durable_consumption_before_session(self):
        service, db, _ = self.service()
        user, ticket, credential = state()
        steps = []

        async def commit():
            steps.append(f"commit:{ticket.state}")

        async def issue(*args, **kwargs):
            self.assertEqual(steps, ["commit:verified"])
            self.assertEqual(kwargs["expected_generation"], "1")
            steps.append("redis:issue")
            return True

        db.commit.side_effect = commit
        service.sessions.issue.side_effect = issue
        with patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))), patch(
            "app.services.totp_login_service.now", return_value=AT
        ):
            access, refresh = await service.complete(RAW, "totp", pyotp.TOTP(SEED).at(AT), "127.0.0.1", "v1", None)
        assert access and refresh
        assert steps == ["commit:verified", "redis:issue", "commit:issued"]
        assert ticket.issued_sid and credential.last_step == pyotp.TOTP(SEED).timecode(AT)

    async def test_bad_attempt_persists_and_fifth_cancels(self):
        service, db, _ = self.service()
        user, ticket, credential = state()
        ticket.failed_attempts = 4
        with patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))), patch(
            "app.services.totp_login_service.now", return_value=AT
        ), self.assertRaises(HTTPException) as error:
            await service.complete(RAW, "totp", "invalid", "127.0.0.1", "v1", None)
        assert error.exception.status_code == 401
        assert ticket.failed_attempts == 5 and ticket.state == "cancelled"
        db.commit.assert_awaited_once()
        service.sessions.issue.assert_not_awaited()

    async def test_commit_failure_never_issues_session(self):
        service, db, _ = self.service()
        user, ticket, credential = state()
        db.commit.side_effect = RuntimeError("commit failed")
        with patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))), patch(
            "app.services.totp_login_service.now", return_value=AT
        ), self.assertRaises(RuntimeError):
            await service.complete(RAW, "totp", pyotp.TOTP(SEED).at(AT), "127.0.0.1", "v1", None)
        service.sessions.issue.assert_not_awaited()

    async def test_post_verify_generation_cas_denies_issuance(self):
        service, db, _ = self.service()
        user, ticket, credential = state()
        service.sessions.issue.return_value = False
        with patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))), patch(
            "app.services.totp_login_service.now", return_value=AT
        ), self.assertRaises(HTTPException) as error:
            await service.complete(RAW, "totp", pyotp.TOTP(SEED).at(AT), "127.0.0.1", "v1", None)
        assert error.exception.status_code == 401
        assert ticket.state == "verified"
        db.commit.assert_awaited_once()

    async def test_redis_failure_before_password_verified_factor_fails_closed(self):
        service, db, redis = self.service()
        redis.eval.side_effect = ConnectionError("unavailable")
        with self.assertRaises(ConnectionError):
            await service.complete(RAW, "totp", "000001", "127.0.0.1", "v1", None)
        db.commit.assert_not_awaited()
        service.sessions.issue.assert_not_awaited()

    async def test_cancel_between_durable_verify_and_issue(self):
        service, db, _ = self.service()
        user, ticket, credential = state()

        async def commit():
            ticket.state = "cancelled"

        db.commit.side_effect = commit
        with patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))), patch(
            "app.services.totp_login_service.now", return_value=AT
        ), self.assertRaises(HTTPException) as error:
            await service.complete(RAW, "totp", pyotp.TOTP(SEED).at(AT), "127.0.0.1", "v1", None)
        assert error.exception.status_code == 401
        service.sessions.issue.assert_not_awaited()


class PasswordStageTests(IsolatedAsyncioTestCase):
    async def test_password_success_for_enabled_user_is_challenge_only(self):
        user, _, credential = state()
        db = Mock(scalar=AsyncMock(side_effect=[user, credential]))
        service = AuthService(db)
        with (
            patch("app.services.auth_service._verify_password", return_value=True),
            patch.object(service, "_make_tokens") as tokens,
            patch.object(service, "_store_refresh", AsyncMock()) as store,
            patch("app.services.auth_service.TotpLoginService") as mfa,
        ):
            challenge = TotpChallenge(login_ticket=RAW, expires_in=300)
            mfa.return_value.start = AsyncMock(return_value=challenge)
            result = await service.login("qa", "password", Mock(), audience="v1")
        assert result == challenge
        tokens.assert_not_called()
        store.assert_not_awaited()
        mfa.return_value.start.assert_awaited_once_with(user, credential, "v1")

    async def test_invalid_password_and_bot_never_check_factor_or_issue(self):
        user, _, _ = state()
        for candidate, valid in ((user, False), (None, False), (SimpleNamespace(is_bot=True, is_active=True), True)):
            db = Mock(scalar=AsyncMock(return_value=candidate))
            service = AuthService(db)
            with (
                patch("app.services.auth_service._verify_password", return_value=valid) as verify,
                patch.object(service, "_make_tokens") as tokens,
                patch("app.services.auth_service.TotpLoginService") as mfa,
                self.assertRaises(HTTPException) as error,
            ):
                await service.login("qa", "wrong", Mock())
            assert error.exception.status_code == 401
            db.scalar.assert_awaited_once()
            assert verify.call_count == 1
            if candidate is None or candidate.is_bot:
                from app.services.auth_service import _DUMMY_HASH
                assert verify.call_args.args[1] == _DUMMY_HASH
            tokens.assert_not_called()
            mfa.assert_not_called()


class BackupAndIssueTests(IsolatedAsyncioTestCase):
    async def test_backup_digest_deleted_atomically_once(self):
        user, _, credential = state()
        code = "msng_2fa_" + "A" * 22
        digest = backup_digest(user.id, credential.credential_id, code)
        db = Mock(scalar=AsyncMock(side_effect=[2, digest, 2, None]))
        service = TotpLoginService(db, Mock())
        assert await service._verify_factor(user, credential, "backup", code)
        assert not await service._verify_factor(user, credential, "backup", code)
        for call in db.scalar.await_args_list[1::2]:
            stmt = call.args[0]
            assert "DELETE FROM totp_backup_codes" in str(stmt)
            assert "RETURNING" in str(stmt)
            assert code not in str(stmt)

    async def test_session_issue_generation_passed_to_lua(self):
        from app.services.session_store import SessionStore
        redis = Mock(eval=AsyncMock(return_value=0))
        result = await SessionStore(redis).issue(42, CID, expected_generation="epoch")
        assert not result
        args = redis.eval.await_args.args
        assert "ARGV[6] ~= generation" in args[0]
        assert args[-1] == "epoch"
        assert "refresh:42:" + CID in args

    async def test_failed_issue_commit_revokes_exact_orphan(self):
        user, ticket, credential = state()
        ticket.state = "verified"
        db = Mock(commit=AsyncMock(side_effect=RuntimeError("commit failed")))
        service = TotpLoginService(db, Mock(get=AsyncMock(return_value=None)))
        service.sessions.issue = AsyncMock(return_value=True)
        service.sessions.revoke_one = AsyncMock()
        with patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))), patch(
            "app.services.totp_login_service.now", return_value=AT
        ), self.assertRaises(RuntimeError):
            await service._issue_verified(ticket.digest, "v1", None)
        assert ticket.issued_sid
        service.sessions.revoke_one.assert_awaited_once_with(user.id, ticket.issued_sid)


class LimitAndSchemaTests(IsolatedAsyncioTestCase):
    async def test_stale_ticket_only_global_ip_budget(self):
        user, ticket, credential = state()
        db = Mock(commit=AsyncMock())
        service = TotpLoginService(db, Mock(get=AsyncMock(return_value=None)))
        for attr, value in (("state", "cancelled"), ("expires_at", AT), ("auth_epoch", 123)):
            user, ticket, credential = state()
            setattr(ticket, attr, value)
            with (
                patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))),
                patch("app.services.totp_login_service.now", return_value=AT),
                patch("app.services.totp_login_service.rate_limit", new_callable=AsyncMock) as limits,
                self.assertRaises(HTTPException) as error,
            ):
                await service.complete(RAW, "totp", "000001", "127.0.0.1", "v1", None)
            assert error.exception.status_code == 401
            assert limits.await_count == 1
            assert limits.await_args.args[1] == "totp:attempt:ip:127.0.0.1"

    async def test_pair_limit_before_account_and_no_duplicate_global_limit(self):
        user, ticket, credential = state()
        db = Mock(commit=AsyncMock())
        service = TotpLoginService(db, Mock(get=AsyncMock(return_value=None)))
        with (
            patch.object(service, "_locked", AsyncMock(return_value=(user, ticket, credential))),
            patch("app.services.totp_login_service.now", return_value=AT),
            patch("app.services.totp_login_service.rate_limit", new_callable=AsyncMock) as limits,
            self.assertRaises(HTTPException),
        ):
            await service.complete(RAW, "totp", "bad", "127.0.0.1", "v1", None, prelimited=True)
        assert [x.args[1] for x in limits.await_args_list] == ["totp:attempt:pair:127.0.0.1:42", "totp:attempt:account:42"]
        assert ticket.failed_attempts == 1
        db.commit.assert_awaited_once()

    async def test_startup_rejects_mismatched_nonempty_schema(self):
        from app.routers.health import check_schema_before_start
        from app.models.user import User
        from sqlalchemy import select
        from app.scripts.bootstrap_db import REVISION

        assert "password_hash_mfa" in str(select(User))
        assert "users.password_hash," not in str(select(User))
        assert "users.is_bot_mfa" in str(select(User.is_bot))
        db = Mock(scalar=AsyncMock(side_effect=["alembic_version", "44_video_posters"]))
        with self.assertRaisesRegex(RuntimeError, "Unexpected database revision"):
            await check_schema_before_start(db)
        db.scalar.side_effect = ["alembic_version", REVISION]
        await check_schema_before_start(db)
        db.scalar.side_effect = [None, "users"]
        with self.assertRaisesRegex(RuntimeError, "Unknown initialized database revision"):
            await check_schema_before_start(db)
        db.scalar.side_effect = [None, None]
        await check_schema_before_start(db)
