"""Strict JWT claim handling while retaining previously issued HS256 sessions."""
import base64
import hashlib
import hmac
import json
import os
import time
import unittest
from unittest.mock import patch


class JwtCompatibility(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "DATABASE_URL": "postgresql+asyncpg://localhost/unused",
            "JWT_SECRET": "k"*64,
            "CRYPTO_KEY": "00"*32,
        }))
        from app.core.config import settings
        self.key = "k"*64
        self.enterContext(patch.object(settings, "JWT_SECRET", self.key))

    def legacy_token(self, payload, algorithm="HS256"):
        # Historical JWS serialization from python-jose, with the same HS256 key.
        def encode(value):
            return base64.urlsafe_b64encode(value).rstrip(b"=")
        head = encode(json.dumps({"alg":algorithm,"typ":"JWT"},separators=(",",":")).encode())
        body = encode(json.dumps(payload,separators=(",",":")).encode())
        signed = head + b"." + body
        signature = encode(hmac.digest(self.key.encode(), signed, hashlib.sha256))
        return (signed+b"."+signature).decode()

    def test_existing_tokens_and_new_round_trip(self):
        from app.core.jwt import create_access_token, create_refresh_token, decode_access_token, decode_refresh_token
        exp = int(time.time())+600
        self.assertEqual(decode_access_token(self.legacy_token({"sub":"12","exp":exp,"sid":"old-sid","type":"access"})),(12,"old-sid"))
        self.assertEqual(decode_refresh_token(self.legacy_token({"sub":"12","exp":exp,"jti":"old-sid","type":"refresh"})),(12,"old-sid"))
        self.assertEqual(decode_access_token(create_access_token(12,"new-sid")),(12,"new-sid"))
        self.assertEqual(decode_refresh_token(create_refresh_token(12))[0],12)

    def test_invalid_claims_and_algorithm_fail_closed(self):
        from app.core.jwt import JWTError, decode_access_token
        valid = {"sub":"12","exp":int(time.time())+600,"sid":"session","type":"access"}
        for change in ({"sub":"not-an-id"},{"sub":"0"},{"sub":42},{"sid":""},{"sid":[]},{"type":"refresh"},
                       {"exp":0},{"exp":"bad"}):
            with self.subTest(change=change), self.assertRaises(JWTError):
                decode_access_token(self.legacy_token({**valid,**change}))
        for missing in valid:
            with self.subTest(missing=missing), self.assertRaises(JWTError):
                decode_access_token(self.legacy_token({k:v for k,v in valid.items() if k!=missing}))
        with self.assertRaises(JWTError):
            decode_access_token(self.legacy_token(valid, "HS384"))
