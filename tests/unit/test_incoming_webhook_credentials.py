"""Webhook credentials authorize a fixed target, never a generic API session."""
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.incoming_webhook_auth import get_incoming_webhook
from app.services.bot_service import token_digest
from app.services.incoming_webhook_service import delivery_id


class IncomingWebhookCredentialsTest(IsolatedAsyncioTestCase):
    async def test_digest_lookup_expiry_revocation_and_active_bot(self):
        token="msng_hook_"+"A"*43
        db=SimpleNamespace(scalar=AsyncMock(return_value=None))
        credentials=HTTPAuthorizationCredentials(scheme="Bearer",credentials=token)
        request=SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        with patch("app.core.incoming_webhook_auth.get_redis"),patch("app.core.incoming_webhook_auth.rate_limit",AsyncMock()):
            with self.assertRaises(HTTPException) as error:
                await get_incoming_webhook(request,credentials,db)
        self.assertEqual(error.exception.status_code,401)
        sql=str(db.scalar.await_args.args[0].compile(compile_kwargs={"literal_binds":True}))
        self.assertIn(token_digest(token),sql)
        self.assertNotIn(token,sql)
        self.assertIn("incoming_webhooks.revoked_at IS NULL",sql)
        self.assertIn("incoming_webhooks.expires_at >",sql)
        self.assertIn("users.is_bot_mfa IS true",sql)
        self.assertIn("users.is_active IS true",sql)

    def test_delivery_id_is_stable_and_distinct_per_hook_or_event(self):
        self.assertEqual(delivery_id(1,"backup-1"),delivery_id(1,"backup-1"))
        self.assertNotEqual(delivery_id(1,"backup-1"),delivery_id(2,"backup-1"))
        self.assertNotEqual(delivery_id(1,"backup-1"),delivery_id(1,"backup-2"))
