"""Offline contract checks: both API surfaces use the same routes and cookie scope."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from starlette.routing import WebSocketRoute


class ApiVersioning(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "DATABASE_URL": "postgresql+asyncpg://localhost/unused",
            "JWT_SECRET": "test-only",
            "CRYPTO_KEY": "11" * 32,
            "MEDIA_DIR": str(root),
        }))
        self.enterContext(patch("app.services.emoji_service.EMOJI_DIR", str(root / "emojis")))
        from app.main import api_v1, app
        from app.core.database import get_db

        self.app, self.api_v1 = app, api_v1
        for target in (app, api_v1):
            target.dependency_overrides[get_db] = lambda: None
            self.addCleanup(target.dependency_overrides.pop, get_db, None)

    async def request(self, method, path, body=None):
        send = AsyncMock()
        receive = AsyncMock(return_value={
            "type": "http.request", "body": json.dumps(body).encode() if body else b"",
            "more_body": False,
        })
        await self.app({
            "type": "http", "asgi": {"version": "3.0"}, "method": method,
            "path": path, "root_path": "", "query_string": b"", "scheme": "http",
            "server": ("test", 80), "client": ("127.0.0.1", 12345), "http_version": "1.1",
            "headers": [(b"content-type", b"application/json"), (b"host", b"test")],
        }, receive, send)
        events = [call.args[0] for call in send.await_args_list]
        start = events[0]
        return start["status"], start["headers"], b"".join(e.get("body", b"") for e in events[1:])

    async def test_v1_schema_has_same_application_contract(self):
        legacy_status, _, legacy_body = await self.request("GET", "/openapi.json")
        v1_status, _, v1_body = await self.request("GET", "/api/v1/openapi.json")
        self.assertEqual((legacy_status, v1_status), (200, 200))
        legacy, v1 = json.loads(legacy_body), json.loads(v1_body)
        self.assertEqual(set(v1["paths"]), {p for p in legacy["paths"] if not p.startswith("/health/")})
        self.assertEqual(v1["info"]["version"], "1.0.0")
        self.assertIn({"url": "/api/v1"}, v1["servers"])
        self.assertIn("/ws", [r.path for r in self.api_v1.routes if isinstance(r, WebSocketRoute)])
        status, _, page = await self.request("GET", "/api/v1/docs")
        self.assertEqual(status, 200)
        self.assertIn(b"/api/v1/openapi.json", page)

    async def test_login_and_logout_cookies_have_matching_path(self):
        with (
            patch("app.routers.auth.AuthService") as service,
            patch("app.routers.auth.TokenService") as tokens,
            patch("app.routers.auth.get_redis"),
        ):
            service.return_value.check_rate_limit = AsyncMock()
            service.return_value.login = AsyncMock(return_value=("access", "refresh"))
            tokens.return_value.logout = AsyncMock()
            for prefix in ("", "/api/v1"):
                status, headers, _ = await self.request("POST", prefix + "/auth/login", {
                    "username": "alice", "password": "dummy",
                })
                self.assertEqual(status, 200)
                cookie = next(v for k, v in headers if k == b"set-cookie")
                self.assertIn(("Path=" + prefix + "/auth").encode(), cookie)
                self.assertIn(b"HttpOnly", cookie)
                status, headers, _ = await self.request("POST", prefix + "/auth/logout")
                self.assertEqual(status, 204)
                cookie = next(v for k, v in headers if k == b"set-cookie")
                self.assertIn(("Path=" + prefix + "/auth").encode(), cookie)
                self.assertIn(b"Max-Age=0", cookie)

    async def test_private_media_is_not_served_without_bearer(self):
        for prefix in ("", "/api/v1"):
            status, _, _ = await self.request("GET", prefix + "/media/private.jpg")
            self.assertEqual(status, 401)

    async def test_v1_errors_are_additive_and_legacy_is_unchanged(self):
        legacy, _, legacy_body = await self.request("GET", "/not-an-endpoint")
        versioned, _, versioned_body = await self.request("GET", "/api/v1/not-an-endpoint")
        self.assertEqual((legacy, versioned), (404, 404))
        self.assertEqual(json.loads(legacy_body), {"detail": "Not Found"})
        self.assertEqual(json.loads(versioned_body), {
            "detail": "Not Found", "error": {"code": "not_found", "message": "Not Found"},
        })
        status, headers, body = await self.request("GET", "/api/v1/users/me")
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body)["error"]["code"], "unauthenticated")
        self.assertIn(b"www-authenticate", dict(headers))
        status, headers, body = await self.request("GET", "/api/v1/auth/login")
        self.assertEqual(status, 405)
        self.assertEqual(json.loads(body)["error"]["code"], "method_not_allowed")
        self.assertIn(b"POST", dict(headers)[b"allow"])

    async def test_v1_validation_does_not_echo_password_input(self):
        status, _, body = await self.request("POST", "/api/v1/auth/login", {
            "username": "alice", "password": {"invalid": "secret-marker-test-only"},
        })
        self.assertEqual(status, 422)
        result = json.loads(body)
        self.assertEqual(result["error"]["code"], "validation_error")
        self.assertEqual(result["detail"][0]["loc"], ["body", "password"])
        self.assertEqual(set(result["detail"][0]), {"loc", "msg", "type"})
        self.assertNotIn(b"secret-marker-test-only", body)

    async def test_v1_openapi_documents_error_envelope(self):
        status, _, body = await self.request("GET", "/api/v1/openapi.json")
        self.assertEqual(status, 200)
        spec = json.loads(body)
        responses = spec["paths"]["/auth/login"]["post"]["responses"]
        for key in ("default", "422"):
            schema = responses[key]["content"]["application/json"]["schema"]
            self.assertEqual(schema["$ref"], "#/components/schemas/ApiErrorResponse")
        self.assertIn("rate_limited", spec["components"]["schemas"]["ErrorCode"]["enum"])

    async def test_429_preserves_retry_after(self):
        from fastapi import HTTPException
        from app.services.auth_service import AuthService

        redis = AsyncMock()
        redis.incr.return_value = 6
        redis.ttl.return_value = 37
        with self.assertRaises(HTTPException) as error:
            await AuthService(AsyncMock()).check_rate_limit("127.0.0.1", redis)
        self.assertEqual(error.exception.status_code, 429)
        self.assertEqual(error.exception.headers["Retry-After"], "37")

    async def test_unhandled_error_is_safe_json(self):
        from fastapi import FastAPI
        from app.core.api_errors import install_v1_error_handlers

        isolated = FastAPI()
        install_v1_error_handlers(isolated)

        @isolated.get("/boom")
        async def boom():
            raise RuntimeError("sensitive-test-only")

        previous = self.app
        self.app = isolated
        send = AsyncMock()
        try:
            with self.assertRaises(RuntimeError):
                await isolated({
                    "type": "http", "asgi": {"version": "3.0"}, "method": "GET",
                    "path": "/boom", "root_path": "", "query_string": b"", "scheme": "http",
                    "server": ("test", 80), "http_version": "1.1", "headers": [],
                }, AsyncMock(), send)
        finally:
            self.app = previous
        events = [call.args[0] for call in send.await_args_list]
        self.assertEqual(events[0]["status"], 500)
        body = events[1]["body"]
        self.assertEqual(json.loads(body)["error"]["code"], "internal_error")
        self.assertNotIn(b"sensitive-test-only", body)
