from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import bcrypt

from app.scripts.reset_owner_password import reset_owner


class OwnerPasswordResetTests(IsolatedAsyncioTestCase):
    async def test_only_configured_human_owner_with_locked_row(self):
        user = SimpleNamespace(id=42, is_bot=False, is_active=True, password_hash="old", auth_epoch=7, factor_session_epoch=3)
        db = Mock(scalar=AsyncMock(return_value=user), flush=AsyncMock(), commit=AsyncMock())
        redis = Mock()
        with patch("app.scripts.reset_owner_password.PasswordRecoveryStore") as store, patch(
            "app.scripts.reset_owner_password.revoke_all", new_callable=AsyncMock
        ) as revoke:
            store.return_value.invalidate = AsyncMock()
            await reset_owner(db, redis, "owner-new-pass")
            assert "FOR UPDATE" in str(db.scalar.await_args.args[0])
            assert user.auth_epoch == 8 and user.factor_session_epoch == 4
            assert bcrypt.checkpw(b"owner-new-pass", user.password_hash.encode())
            store.return_value.invalidate.assert_awaited_once_with(42)
            revoke.assert_awaited_once_with(redis,42)
            db.flush.assert_awaited_once()
            db.commit.assert_awaited_once()

    async def test_invalid_or_bot_account_never_changed(self):
        db = Mock(scalar=AsyncMock(return_value=SimpleNamespace(is_bot=True,is_active=True)), commit=AsyncMock())
        with self.assertRaises(RuntimeError):
            await reset_owner(db, Mock(), "owner-new-pass")
        db.commit.assert_not_awaited()
        db.scalar.reset_mock()
        with self.assertRaises(ValueError):
            await reset_owner(db, Mock(), "short")
        db.scalar.assert_not_awaited()
