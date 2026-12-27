"""Credential storage, scope and expiration are independent of human auth."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.bot_auth import BotPrincipal, get_bot
from app.services.bot_service import BotService, token_digest


class BotCredentialsTest(IsolatedAsyncioTestCase):
    async def test_authorization_sql_does_not_contain_secret_and_excludes_invalid_tokens(self):
        secret = "msng_bot_" + "Z" * 43
        db = SimpleNamespace(scalar=AsyncMock(return_value=None))
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=secret)
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        with patch("app.core.bot_auth.get_redis"), patch("app.core.bot_auth.rate_limit", AsyncMock()):
            with self.assertRaises(HTTPException) as error:
                await get_bot(request, credentials, db)
        self.assertEqual(error.exception.status_code, 401)
        query = db.scalar.await_args.args[0].compile(compile_kwargs={"literal_binds":True})
        sql = str(query)
        self.assertNotIn(secret, sql)
        self.assertIn(token_digest(secret), sql)
        self.assertIn("bot_tokens.revoked_at IS NULL", sql)
        self.assertIn("bot_tokens.expires_at >", sql)
        self.assertIn("users.is_bot_mfa IS true", sql)
        self.assertIn("users.is_active IS true", sql)

    def test_expired_metadata_and_scope_fail_closed(self):
        now = datetime.now(timezone.utc)
        record = SimpleNamespace(id=1,name="Example",prefix="msng_bot_12345678",scope_mask=4,
                                 token_hash="sensitive",created_at=now-timedelta(days=2),
                                 expires_at=now-timedelta(days=1),revoked_at=None)
        rendered = BotService.render_token(record)
        self.assertEqual(rendered["status"],"expired")
        self.assertEqual(rendered["scopes"],["messages:write"])
        self.assertNotIn("token_hash",rendered)
        record.revoked_at = now
        self.assertEqual(BotService.render_token(record)["status"],"revoked")
        principal = BotPrincipal(1,4)
        principal.require("messages:write")
        with self.assertRaises(HTTPException) as error:
            principal.require("messages:read")
        self.assertEqual(error.exception.status_code,403)
