"""Offline contract checks: both API surfaces use the same routes and cookie scope."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from starlette.routing import Match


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

    async def request(self, method, path, body=None, *, raw=None, extra_headers=()):
        path, _, query = path.partition("?")
        send = AsyncMock()
        receive = AsyncMock(return_value={
            "type": "http.request", "body": raw if raw is not None else (json.dumps(body).encode() if body else b""),
            "more_body": False,
        })
        await self.app({
            "type": "http", "asgi": {"version": "3.0"}, "method": method,
            "path": path, "root_path": "", "query_string": query.encode(), "scheme": "http",
            "server": ("test", 80), "client": ("127.0.0.1", 12345), "http_version": "1.1",
            "headers": [(b"content-type", b"application/json"), (b"host", b"test"), *extra_headers],
        }, receive, send)
        events = [call.args[0] for call in send.await_args_list]
        start = events[0]
        return start["status"], start["headers"], b"".join(e.get("body", b"") for e in events[1:])

    async def test_v1_schema_has_same_application_contract(self):
        legacy_status, _, legacy_body = await self.request("GET", "/openapi.json")
        v1_status, _, v1_body = await self.request("GET", "/api/v1/openapi.json")
        self.assertEqual((legacy_status, v1_status), (200, 200))
        legacy, v1 = json.loads(legacy_body), json.loads(v1_body)
        # Machine and rich-v1 endpoints intentionally exist only on the versioned API.
        bot_paths = {"/bot/chats", "/bot/chats/{chat_id}/messages"}
        hook_path = "/hooks/incoming"
        integration_paths = bot_paths | {hook_path, "/capabilities", "/chats/direct/messages/rich",
                                        "/chats/{chat_id}/messages/rich", "/chats/{chat_id}/messages/{message_id}/rich",
                                        "/push/subscriptions", "/push/subscriptions/{subscription_id}"}
        self.assertEqual(set(v1["paths"]) - set(legacy["paths"]), integration_paths)
        self.assertEqual(set(v1["paths"]) - integration_paths, {p for p in legacy["paths"] if not p.startswith("/health/")})
        for path in bot_paths:
            for operation in v1["paths"][path].values():
                self.assertEqual(operation["security"], [{"BotToken": []}])
        self.assertEqual(v1["paths"][hook_path]["post"]["security"], [{"IncomingWebhookToken": []}])
        self.assertNotIn("BotToken", legacy["components"]["securitySchemes"])
        self.assertNotIn("IncomingWebhookToken", legacy["components"]["securitySchemes"])
        self.assertEqual(v1["info"]["version"], "1.0.0")
        self.assertIn({"url": "/api/v1"}, v1["servers"])
        scope = {"type": "websocket", "path": "/ws", "root_path": "", "scheme": "ws"}
        self.assertTrue(any(route.matches(scope)[0] == Match.FULL for route in self.api_v1.routes))
        status, _, page = await self.request("GET", "/api/v1/docs")
        self.assertEqual(status, 200)
        self.assertIn(b"/api/v1/openapi.json", page)
        self.assertIn(b"/api/v1/docs/assets/swagger-ui-bundle.js", page)
        self.assertNotIn(b"cdn.jsdelivr", page)
        status, _, page = await self.request("GET", "/api/v1/redoc")
        self.assertEqual(status, 200)
        self.assertIn(b"/api/v1/docs/assets/redoc.standalone.js", page)
        self.assertNotIn(b"fonts.googleapis", page)

    async def test_v1_route_inventory_matches_credential_exchange_contract(self):
        status, _, body = await self.request("GET", "/api/v1/openapi.json")
        self.assertEqual(status, 200)
        schema = json.loads(body)
        policy = json.loads(Path("tests/local/route_inventory.json").read_text())
        inventory = {key: category for category, keys in policy.items() for key in keys}
        actual = {
            f"{method.upper()} {path}": operation
            for path, methods in schema["paths"].items()
            for method, operation in methods.items() if method in {"get", "post", "patch", "put", "delete"}
        }
        self.assertEqual(set(actual), set(inventory))
        for key, operation in actual.items():
            self.assertEqual(bool(operation.get("security")), inventory[key] not in {"public", "credential_exchange"}, key)
        for route in ("/auth/totp/setup", "/auth/totp/confirm", "/auth/totp/disable"):
            self.assertTrue(schema["paths"][route]["post"]["security"])
        self.assertFalse(schema["paths"]["/auth/totp/recovery/confirm"]["post"].get("security"))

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

    async def test_totp_challenge_never_sets_cookie_both_api_surfaces(self):
        from app.schemas.totp import TotpChallenge

        challenge = TotpChallenge(login_ticket="synthetic-ticket", expires_in=300)
        with (
            patch("app.routers.auth.AuthService") as auth,
            patch("app.routers.auth.TotpLoginService") as totp,
            patch("app.routers.auth.get_redis"),
            patch("app.core.totp_exchange_route.get_redis"),
            patch("app.core.totp_exchange_route.rate_limit", new_callable=AsyncMock),
        ):
            auth.return_value.check_rate_limit = AsyncMock()
            auth.return_value.login = AsyncMock(return_value=challenge)
            totp.return_value.complete = AsyncMock(return_value=("access", "refresh"))
            totp.return_value.cancel = AsyncMock()
            for prefix, audience in (("", "legacy"), ("/api/v1", "v1")):
                status, headers, body = await self.request("POST", prefix + "/auth/login", {
                    "username": "alice", "password": "dummy",
                })
                self.assertEqual(status, 202)
                self.assertEqual(json.loads(body), challenge.model_dump())
                self.assertNotIn(b"set-cookie", dict(headers))
                self.assertEqual(dict(headers)[b"cache-control"], b"private, no-store")
                self.assertEqual(auth.return_value.login.await_args.kwargs["audience"], audience)
                status, headers, body = await self.request("POST", prefix + "/auth/login/totp", {
                    "login_ticket": "synthetic-ticket", "method": "totp", "code": "000001",
                })
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body), {"access_token": "access", "token_type": "bearer"})
                self.assertIn(("Path=" + prefix + "/auth").encode(), dict(headers)[b"set-cookie"])
                self.assertEqual(totp.return_value.complete.await_args.args[-2], audience)
                status, headers, _ = await self.request("POST", prefix + "/auth/login/totp/cancel", {
                    "login_ticket": "synthetic-ticket",
                })
                self.assertEqual(status, 204)
                self.assertNotIn(b"set-cookie", dict(headers))
                self.assertEqual(totp.return_value.cancel.await_args.args[-1], audience)

    async def test_totp_schema_and_validation_are_private(self):
        for prefix in ("", "/api/v1"):
            status, _, schema = await self.request("GET", prefix + "/openapi.json")
            self.assertEqual(status, 200)
            spec = json.loads(schema)
            login = spec["paths"]["/auth/login"]["post"]["responses"]
            self.assertIn("202", login)
            self.assertIn("TokenResponse", json.dumps(login["200"]))
            self.assertIn("TotpChallenge", json.dumps(login["202"]))
            for route in ("/auth/login/totp", "/auth/login/totp/cancel"):
                self.assertFalse(spec["paths"][route]["post"].get("security"))
            with patch("app.core.totp_exchange_route.get_redis"), patch("app.core.totp_exchange_route.rate_limit", new_callable=AsyncMock):
                status, _, body = await self.request("POST", prefix + "/auth/login/totp", {
                    "login_ticket": "ticket-should-not-echo", "method": "totp",
                    "code": {"secret": "secret-should-not-echo"},
                })
            self.assertEqual(status, 422)
            self.assertNotIn(b"secret-should-not-echo", body)
            self.assertNotIn(b"ticket-should-not-echo", body)

    async def test_totp_scoped_pre_body_limit_and_no_double_count(self):
        from fastapi import HTTPException

        for prefix in ("", "/api/v1"):
            with (
                patch("app.core.totp_exchange_route.get_redis"),
                patch("app.core.totp_exchange_route.rate_limit", new_callable=AsyncMock) as limit,
                patch("app.routers.auth.TotpLoginService") as service,
                patch("app.routers.auth.get_redis"),
            ):
                service.return_value.complete = AsyncMock(return_value=("access", "refresh"))
                path = prefix + "/auth/login/totp"
                for raw, expected in ((b"{", 422), (b"x" * 4097, 413)):
                    code, _, _ = await self.request("POST", path, raw=raw)
                    self.assertEqual(code, expected)
                code, _, _ = await self.request("POST", path, raw=b"{}", extra_headers=((b"content-length", b"9999"),))
                self.assertEqual(code, 413)
                code, _, _ = await self.request("POST", path, {"login_ticket": "test", "method": "totp", "code": "000001", "extra": 1})
                self.assertEqual(code, 422)
                self.assertEqual(limit.await_count, 4)
                service.return_value.complete.assert_not_awaited()
                limit.side_effect = HTTPException(429, "Too many requests", headers={"Retry-After": "30"})
                code, headers, _ = await self.request("POST", path, raw=b"{")
                self.assertEqual(code, 429)
                self.assertEqual(dict(headers)[b"retry-after"], b"30")
                limit.side_effect = None
                code, _, _ = await self.request("POST", path, {"login_ticket": "test", "method": "totp", "code": "000001"})
                self.assertEqual(code, 200)
                self.assertTrue(service.return_value.complete.await_args.kwargs["prelimited"])
                self.assertEqual(limit.await_count, 6)

    async def test_last_backup_response_has_only_scoped_setup_proof(self):
        from app.schemas.totp import TotpRecoveryChallenge
        answer = TotpRecoveryChallenge(setup_ticket="pending", purpose="recovery", expires_in=600,
                                       seed="synthetic", backup_codes=["dummy"])
        for prefix in ("", "/api/v1"):
            with (
                patch("app.core.totp_exchange_route.get_redis"),
                patch("app.core.totp_exchange_route.rate_limit", new_callable=AsyncMock) as limiter,
                patch("app.routers.auth.get_redis"),
                patch("app.routers.auth.TotpLoginService") as service,
                patch("app.routers.auth.TotpManagementService") as management,
            ):
                service.return_value.complete = AsyncMock(return_value=answer)
                management.return_value.confirm = AsyncMock()
                status, headers, body = await self.request("POST", prefix + "/auth/login/totp", {
                    "login_ticket": "test", "method": "backup", "code": "dummy",
                })
                self.assertEqual(status, 202)
                self.assertNotIn(b"set-cookie", dict(headers))
                self.assertEqual(dict(headers)[b"cache-control"], b"private, no-store")
                self.assertEqual(json.loads(body), answer.model_dump())
                self.assertNotIn("access_token", json.loads(body))
                status, headers, _ = await self.request("POST", prefix + "/auth/totp/recovery/confirm", {
                    "setup_ticket": "pending", "acknowledged": True, "action": "disable",
                })
                self.assertEqual(status, 204)
                self.assertNotIn(b"set-cookie", dict(headers))
                self.assertTrue(management.return_value.confirm.await_args.kwargs["prelimited"])
                self.assertEqual(limiter.await_count, 2)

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

    async def test_legacy_validation_does_not_echo_password_input(self):
        status, _, body = await self.request("POST", "/auth/login", {
            "username": "alice", "password": {"invalid": "secret-legacy-test-only"},
        })
        self.assertEqual(status, 422)
        self.assertNotIn(b"secret-legacy-test-only", body)
        self.assertNotIn(b'"input"', body)
        self.assertIn("detail", json.loads(body))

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
        redis.eval.side_effect = [(1, 37), (1, 37), (6, 37)]
        with self.assertRaises(HTTPException) as error:
            await AuthService(AsyncMock()).check_rate_limit("127.0.0.1", "alice", redis)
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

    async def test_successful_contracts_are_documented_on_both_surfaces(self):
        targets = {
            ("/auth/login", "post", "200"): "TokenResponse",
            ("/auth/invite", "post", "200"): "InviteResponse",
            ("/auth/ws/ticket", "post", "200"): "WsTicketResponse",
            ("/users/me", "get", "200"): "UserProfileResponse",
            ("/users/me", "patch", "200"): "UserProfileResponse",
            ("/users/me/dnd", "get", "200"): "DndPreferencesResponse",
            ("/users/me/appearance", "get", "200"): "AppearancePreference",
            ("/users/me/appearance", "patch", "200"): "AppearancePreference",
            ("/users/me/dnd", "patch", "200"): "TemporaryDndResponse",
            ("/users/me/dnd/schedule", "patch", "200"): "ScheduledDndResponse",
            ("/users/search", "get", "200"): "UserSearchResponse",
            ("/users/directory", "get", "200"): "UserDirectoryResponse",
            ("/users/me/avatar", "post", "201"): "AvatarUploadResponse",
            ("/users/me/avatar", "get", "200"): "AvatarResponse",
            ("/users/me/avatar/history", "get", "200"): "AvatarResponse",
            ("/users/{user_id}/avatar", "get", "200"): "AvatarResponse",
            ("/chats/{chat_id}/avatar", "get", "200"): "AvatarResponse",
            ("/chats/{chat_id}/avatar", "post", "201"): "AvatarUploadResponse",
            ("/chats/{chat_id}/avatar/history", "get", "200"): "AvatarResponse",
            ("/contacts", "get", "200"): "ContactResponse",
            ("/contacts/blocked", "get", "200"): "BlockedUserResponse",
            ("/users/me/blocked", "get", "200"): "BlockedUserResponse",
            ("/contacts", "post", "201"): "ContactCreatedResponse",
            ("/admin/media-settings", "get", "200"): "MediaSettingsResponse",
            ("/media/upload", "post", "200"): "MediaResponse",
            ("/emojis/", "get", "200"): "EmojiListResponse",
            ("/emojis/", "post", "201"): "EmojiResponse",
        }
        for prefix in ("", "/api/v1"):
            status, _, body = await self.request("GET", prefix + "/openapi.json")
            self.assertEqual(status, 200)
            spec = json.loads(body)
            for (path, method, code), name in targets.items():
                schema = spec["paths"][path][method]["responses"][code]["content"]["application/json"]["schema"]
                self.assertEqual(schema.get("items", schema)["$ref"], f"#/components/schemas/{name}", path)
            avatar = spec["components"]["schemas"]["AvatarResponse"]["properties"]
            self.assertEqual(avatar["created_at"]["format"], "date-time")
            media = spec["paths"]["/media/{path}"]["get"]["responses"]["200"]["content"]
            self.assertEqual(media["image/jpeg"]["schema"]["format"], "binary")
            self.assertNotIn("application/json", media)

    async def test_user_profile_search_and_contacts_preserve_payload(self):
        from datetime import UTC, datetime
        from types import SimpleNamespace
        from app.core.deps import get_current_user
        from app.models.contact import ContactStatus
        from fastapi.encoders import jsonable_encoder

        user = SimpleNamespace(id=6, username="alice", last_seen=datetime(2026, 12, 25, tzinfo=UTC), show_last_seen=True, font_size="default", notification_level=None, dnd_until=None, dnd_schedule_start=None, dnd_schedule_end=None, dnd_schedule_timezone=None, is_admin=False, recovery_requested_at=datetime(2026, 12, 26, tzinfo=UTC), recovery_used_at=None)
        avatar = SimpleNamespace(id=7, path="/media/avatars/users/test.jpg")
        for target in (self.app, self.api_v1):
            target.dependency_overrides[get_current_user] = lambda: user
            self.addCleanup(target.dependency_overrides.pop, get_current_user, None)
        profile = {"id": user.id, "username": user.username, "last_seen": user.last_seen,
                   "avatar_url": avatar.path, "avatar_id": avatar.id, "is_admin": False, "can_manage_roles": False, "status": "test", "show_last_seen": True, "font_size": "default", "notification_level": None, "dnd_until": None, "dnd_schedule": None,
                   "recovery_requested_at": user.recovery_requested_at, "recovery_used_at": None, "recovery_pending": True}
        search = [{"id": 8, "username": "bob", "avatar_url": None}]
        contacts = [{"id": 9, "contact_user_id": 8, "avatar_url": None, "username": "bob",
                     "status": ContactStatus.accepted, "has_unread": False, "is_online": True, "is_active": True, "last_message": None, "last_seen_at": None}]
        created = {"id": 9, "contact_user_id": 8, "username": "bob"}
        with (
            patch("app.routers.users.AvatarService") as avatars,
            patch("app.routers.users.get_redis") as redis,
            patch("app.routers.users.ContactService") as users,
            patch("app.routers.contacts.ContactService") as contact_service,
            patch("app.routers.contacts.get_redis"),
        ):
            avatars.return_value.get_current_user_avatar = AsyncMock(return_value=avatar)
            from unittest.mock import MagicMock
            pipeline = MagicMock()
            pipeline.execute = AsyncMock(return_value=["test", 1])
            redis.return_value.pipeline.return_value.__aenter__.return_value = pipeline
            users.return_value.search_users = AsyncMock(return_value=search)
            contact_service.return_value.list_contacts = AsyncMock(return_value=contacts)
            contact_service.return_value.add_contact = AsyncMock(return_value=created)
            for prefix in ("", "/api/v1"):
                for method, path, body, expected, code in (
                    ("GET", "/users/me", None, profile, 200),
                    ("GET", "/users/search?q=bob", None, search, 200),
                    ("GET", "/contacts", None, contacts, 200),
                    ("POST", "/contacts", {"username": "bob"}, created, 201),
                ):
                    status, _, response = await self.request(method, prefix + path, body)
                    self.assertEqual(status, code)
                    actual = json.loads(response)
                    if path == "/users/me":
                        server_time = actual["dnd_server_time"]
                        self.assertLess(abs((datetime.now(UTC) - datetime.fromisoformat(server_time)).total_seconds()), 5)
                        expected = {**expected, "dnd_server_time": server_time}
                    self.assertEqual(actual, jsonable_encoder(expected))

    def test_base_success_contracts_serialize_existing_field_shapes(self):
        from datetime import UTC, datetime
        from fastapi.encoders import jsonable_encoder
        from app.schemas.common import (
            AvatarResponse, AvatarUploadResponse, EmojiResponse, EmojiListResponse,
            MediaResponse, MediaSettingsResponse, UserSearchResponse, WsTicketResponse, InviteResponse,
        )

        avatar = {"id": 1, "url": "/media/avatars/users/a.jpg", "created_at": datetime(2026, 12, 25, tzinfo=UTC)}
        emoji = {"id": 1, "shortcode": "cat", "url": "/media/emojis/cat.png", "can_delete": False}
        for model, payload in (
            (AvatarResponse, avatar),
            (AvatarUploadResponse, {"id": 1, "url": avatar["url"], "size": 1}),
            (EmojiResponse, emoji), (EmojiListResponse, {"emojis": [emoji]}),
            (MediaResponse, {"id": 1, "url": "/media/a.jpg", "original_name": "a.jpg", "size": 1}),
            (MediaSettingsResponse, {"quality": 55, "max_size": 1024, "colors": 64, "ttl_days": 365, "max_upload_mb": 20}),
            (UserSearchResponse, {"id": 1, "username": "alice", "avatar_url": None}),
            (WsTicketResponse, {"ticket": "example"}), (InviteResponse, {"code": "example"}),
        ):
            self.assertEqual(model.model_validate(payload).model_dump(mode="json"), jsonable_encoder(payload), model.__name__)

    async def test_avatar_endpoints_keep_iso_datetime_wire_representation(self):
        from datetime import UTC, datetime
        from types import SimpleNamespace
        from app.core.deps import get_current_user
        from app.routers.users import get_avatar_service
        from fastapi.encoders import jsonable_encoder

        avatar = SimpleNamespace(id=1, path="/media/avatars/users/a.jpg", created_at=datetime(2026, 12, 25, 12, 0, 0, 123, tzinfo=UTC))
        payload = {"id": 1, "url": avatar.path, "created_at": avatar.created_at}
        service = AsyncMock()
        service.get_current_user_avatar.return_value = avatar
        service.get_user_avatar_history.return_value = [avatar]
        for target in (self.app, self.api_v1):
            target.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
            target.dependency_overrides[get_avatar_service] = lambda: service
            self.addCleanup(target.dependency_overrides.pop, get_current_user, None)
            self.addCleanup(target.dependency_overrides.pop, get_avatar_service, None)
        for prefix in ("", "/api/v1"):
            for path, expected in (("/users/me/avatar", payload), ("/users/me/avatar/history", [payload]), ("/users/1/avatar", payload)):
                status, _, body = await self.request("GET", prefix + path)
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body), jsonable_encoder(expected))

    async def test_chat_and_delivery_success_contracts_preserve_exact_payloads(self):
        from datetime import UTC, datetime
        from types import SimpleNamespace
        from unittest.mock import Mock
        from uuid import UUID
        from fastapi.encoders import jsonable_encoder
        from app.core.database import get_db
        from app.core.deps import get_current_user, get_message_writer
        from app.routers.chat import get_chat_service, require_member
        from app.routers.members import get_member_service
        from app.routers.messages import get_message_service
        from app.routers.reactions import get_reaction_service

        now = datetime(2026, 12, 25, 12, 0, 0, 123, tzinfo=UTC)
        client_id = UUID("550e8400-e29b-41d4-a716-446655440000")
        empty_group = {"id": 7, "type": "group", "name": "Team", "avatar_url": None,
                       "last_message": "", "last_message_id": None, "last_sender_id": None,
                       "last_incoming_id": None, "read_through": None, "last_msg_media_id": None,
                       "updated_at": now, "is_online": False, "has_unread": False, "other_user_id": None}
        direct = {**empty_group, "id": 8, "type": "direct", "name": "bob", "other_user_id": 2,
                  "contact_status": "accepted", "status": None, "peer_read_through": None}
        blocked_direct = {**direct, "id": 9, "contact_status": "blocked"}
        del blocked_direct["peer_read_through"]
        reply = {"id": 5, "sender_id": 2, "sender_username": "bob", "content": "original", "media_url": None}
        reactions = [{"emoji": "👍", "user_id": 2}, {"emoji": ":cat:", "user_id": 1, "custom_emoji_url": "/media/emojis/cat.png"}]
        message = {"id": 6, "change_version": 42, "sender_id": 1, "sender_username": "alice", "content": "hello",
                   "created_at": now, "reactions": reactions, "reply_to": reply, "media_url": None}
        new = {**message, "chat_id": 7, "client_id": client_id, "reply_to_id": 5}
        del new["sender_username"]
        retry = {**new, "deduplicated": True, "sender_username": "alice"}
        page = {"messages": [message], "next_cursor": 5, "sync_cursor": None}
        delta = {"messages": [message], "deleted_ids": [4], "sync_cursor": 42, "through": 42, "has_more": False}
        member_list = {"members": [{"id": 1, "avatar_url": None, "username": "alice", "role": "admin", "is_active": True}]}
        gallery = {"media": [{"id": 6, "url": "/media/photo.jpg", "attachment_id": 13}], "next_cursor": None}
        read = {"has_unread": False, "read_through": 6}
        direct_created = {"id": 8, "type": "direct", "created_at": now}
        group_created = {"id": 7, "type": "group", "name": "Team", "created_at": now}
        chat_service = AsyncMock()
        message_service = AsyncMock()
        member_service = AsyncMock()
        reaction_service = AsyncMock()
        chat_service.get_user_chats_list.return_value = [empty_group, direct, blocked_direct]
        chat_service.create_direct_chat.return_value = SimpleNamespace(**direct_created)
        chat_service.create_group_chat.return_value = SimpleNamespace(**group_created)
        message_service.get_history.return_value = page
        message_service.changes.return_value = delta
        message_service.mark_read.return_value = read
        message_service.send_message.side_effect = [new, retry, new, retry]
        member_service.get_members.return_value = member_list
        member_service.add_member.return_value = None
        database = AsyncMock()
        database.execute.return_value = Mock(all=lambda: [SimpleNamespace(id=6, path="/media/photo.jpg", attachment_id=13)])
        dependencies = {
            get_current_user: lambda: SimpleNamespace(id=1),
            get_message_writer: lambda: SimpleNamespace(id=1),
            get_chat_service: lambda: chat_service,
            get_message_service: lambda: message_service,
            get_member_service: lambda: member_service,
            get_reaction_service: lambda: reaction_service,
            get_db: lambda: database,
            require_member: lambda: None,
        }
        for target in (self.app, self.api_v1):
            for dependency, override in dependencies.items():
                target.dependency_overrides[dependency] = override
                self.addCleanup(target.dependency_overrides.pop, dependency, None)
        for prefix in ("", "/api/v1"):
            request_message = {"client_id": str(client_id), "content": "hello", "reply_to_id": 5}
            for method, path, body, expected, code in (
                ("GET", "/chats/", None, {"chats": [empty_group, direct, blocked_direct]}, 200),
                ("POST", "/chats/direct", {"user_id": 2}, direct_created, 201),
                ("POST", "/chats/group", {"name": "Team"}, group_created, 201),
                ("GET", "/chats/7/media", None, gallery, 200),
                ("GET", "/chats/7/messages?cursor=20&mark_read=false", None, page, 200),
                ("GET", "/chats/7/changes?after=30&through=42", None, delta, 200),
                ("POST", "/chats/7/read", {"message_id": 6}, read, 200),
                ("POST", "/chats/7/messages", request_message, new, 201),
                ("POST", "/chats/7/messages", request_message, retry, 201),
                ("PUT", "/chats/7/messages/6", {"new_content": "edited"}, {"ok": True}, 200),
                ("GET", "/chats/7/members", None, member_list, 200),
                ("POST", "/chats/7/members", {"user_id": 2}, None, 201),
                ("POST", "/chats/7/messages/6/reactions", {"emoji": "👍"}, {"ok": True}, 201),
            ):
                status, _, response = await self.request(method, prefix + path, body)
                self.assertEqual(status, code, path)
                self.assertEqual(json.loads(response), jsonable_encoder(expected), path)

    async def test_chat_and_delivery_openapi_response_types(self):
        contracts = {
            ("/chats/", "get", "200"): "ChatListResponse",
            ("/chats/direct", "post", "201"): "DirectChatCreatedResponse",
            ("/chats/group", "post", "201"): "GroupChatCreatedResponse",
            ("/chats/{chat_id}/media", "get", "200"): "GalleryResponse",
            ("/chats/{chat_id}/messages", "get", "200"): "MessageHistoryResponse",
            ("/chats/{chat_id}/changes", "get", "200"): "MessageChangesResponse",
            ("/chats/{chat_id}/threads/", "get", "200"): "ThreadListResponse",
            ("/chats/{chat_id}/threads/{root_id}/messages", "get", "200"): "ThreadHistoryResponse",
            ("/chats/{chat_id}/read", "post", "200"): "ReadResponse",
            ("/chats/{chat_id}/messages", "post", "201"): "SentMessageResponse",
            ("/chats/{chat_id}/messages/{message_id}", "put", "200"): "OkResponse",
            ("/chats/{chat_id}/members", "get", "200"): "MemberListResponse",
            ("/chats/{chat_id}/messages/{message_id}/reactions", "post", "201"): "OkResponse",
        }
        for prefix in ("", "/api/v1"):
            status, _, body = await self.request("GET", prefix + "/openapi.json")
            self.assertEqual(status, 200)
            paths = json.loads(body)["paths"]
            for (path, method, code), name in contracts.items():
                schema = paths[path][method]["responses"][code]["content"]["application/json"]["schema"]
                self.assertEqual(schema["$ref"], f"#/components/schemas/{name}", path)
            schema = paths["/chats/{chat_id}/members"]["post"]["responses"]["201"]["content"]["application/json"]["schema"]
            self.assertEqual(schema["type"], "null")

    async def test_ws_schema_is_available_without_authentication(self):
        from app.schemas.ws import server_event_schema

        for prefix in ("", "/api/v1"):
            status, _, body = await self.request("GET", prefix + "/ws/schema.json")
            self.assertEqual(status, 200)
            schema = json.loads(body)
            self.assertEqual(schema, server_event_schema())
            self.assertEqual(schema["$defs"]["ReplayMessageEvent"]["properties"]["replay"]["const"], True)
            self.assertIn("change_version", schema["$defs"]["NewMessageEvent"]["required"])
            self.assertNotIn("change_version", schema["$defs"]["ReplayMessageEvent"]["properties"])
