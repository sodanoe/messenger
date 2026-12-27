"""Opt-in negative gate: old exact binary deliberately started on a migrated
DISPOSABLE stack (never production) to prove both renamed auth columns.

The orchestrator must launch the verified older API on OLD_BASE_URL, sharing
only this disposable DB/Redis. New API is BASE_URL. No old workers before
migration; no new enrollment in production. This module is not auto-discovered.
"""
import os
import secrets
from urllib.parse import urlparse
from uuid import uuid4

import httpx
import pyotp
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from tests.local.guard import require_local_qa


def main():
    require_local_qa(os.environ)
    from app.core.jwt import decode_access_token_with_epoch

    new = os.environ["BASE_URL"]
    old = os.environ["OLD_BASE_URL"]
    target = urlparse(old)
    reserved = {urlparse(os.environ[key]).port for key in ("BASE_URL", "SECOND_BASE_URL", "DATABASE_URL", "REDIS_URL")}
    if target.scheme != "http" or target.hostname != "127.0.0.1" or target.path != "/api/v1" or (
        not target.port or target.port < 1024 or target.port in reserved | {8000, 8001}
    ) or target.username or target.password or target.query or target.fragment:
        raise RuntimeError("OLD_BASE_URL must be a distinct disposable loopback v1 API")

    def denied(response):
        assert response.status_code in (400, 401, 403, 422, 500, 503), response.status_code
        assert "set-cookie" not in response.headers or "Max-Age=0" in response.headers["set-cookie"]
        try:
            body = response.json()
        except ValueError:
            return
        assert not any(key in body for key in ("access_token", "refresh_token", "ticket", "login_ticket"))

    with (
        httpx.Client(base_url=new, trust_env=False, timeout=15) as api,
        httpx.Client(base_url=old, trust_env=False, timeout=15) as before,
    ):
        old_origin = old.removesuffix("/api/v1")
        assert before.get(old_origin + "/health/live").status_code == 200
        assert before.get(old_origin + "/health/ready").status_code == 503
        admin = api.post("/auth/login", json={"username": os.environ["ADMIN_USERNAME"],
                                             "password": os.environ["ADMIN_PASSWORD"]}).raise_for_status().json()["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin}"}
        invite = api.post("/auth/invite", headers=admin_headers).raise_for_status().json()["code"]
        username, password = "qa_oldbarrier_" + secrets.token_hex(5), secrets.token_hex(16)
        token = api.post("/auth/register", json={"username": username, "password": password, "invite_code": invite}).raise_for_status().json()["access_token"]
        bearer = {"Authorization": f"Bearer {token}"}
        setup = api.post("/auth/totp/setup", headers=bearer, json={"password": password, "purpose": "enable"}).raise_for_status().json()
        assert api.post("/auth/totp/confirm", headers=bearer, json={"setup_ticket": setup["setup_ticket"],
                        "acknowledged": True, "code": pyotp.TOTP(setup["seed"]).now()}).status_code == 204
        challenge = api.post("/auth/login", json={"username": username, "password": password})
        assert challenge.status_code == 202
        result = api.post("/auth/login/totp", json={"login_ticket": challenge.json()["login_ticket"],
                          "method": "backup", "code": setup["backup_codes"][0]}).raise_for_status()
        bearer = {"Authorization": "Bearer " + result.json()["access_token"]}
        refresh = result.cookies.get("refresh_token")
        assert refresh and api.get("/users/me", headers=bearer).status_code == 200

        for prefix in (old_origin, old):
            spare = api.post("/auth/invite", headers=admin_headers).raise_for_status().json()["code"]
            reg = {"username": "qa_oldreg_" + secrets.token_hex(5), "password": secrets.token_hex(16), "invite_code": spare}
            denied(before.post(prefix + "/auth/register", json=reg))
            assert api.post("/auth/register", json=reg).status_code == 200
            denied(before.post(prefix + "/auth/login", json={"username": username, "password": password}))
            denied(before.get(prefix + "/users/me", headers=bearer))
            denied(before.post(prefix + "/auth/refresh", headers={"Cookie": f"refresh_token={refresh}"}))
            denied(before.post(prefix + "/auth/ws/ticket", headers=bearer))
            # Prove the SQL schema barrier, not merely the new ticket wire
            # format. A genuine old-format uid:sid points at a real active SID.
            from redis import Redis
            from app.services.session_store import refresh_key, version_key
            uid, sid, _ = decode_access_token_with_epoch(result.json()["access_token"])
            ticket = secrets.token_hex(16)
            with Redis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis:
                assert redis.get(refresh_key(uid, sid)) == (redis.get(version_key(uid)) or "1")
                redis.set(f"ws:ticket:{ticket}", f"{uid}:{sid}", ex=30)
            url = prefix.replace("http://", "ws://", 1) + "/ws?ticket=" + ticket
            try:
                ws = connect(url, open_timeout=10, close_timeout=2)
            except InvalidStatus as error:
                assert error.response.status_code in (403, 500, 503)
            else:
                ws.close()
                raise AssertionError("old WS accepted a valid-format credential on migrated schema")

        bot = api.post("/admin/bots", headers=admin_headers, json={"username": "qa_oldbot_" + secrets.token_hex(4)}).raise_for_status().json()
        bot_path = f"/admin/bots/{bot['id']}"
        bot_key = api.post(bot_path + "/tokens", headers=admin_headers, json={"name":"barrier","scopes":["chats:read"]}).raise_for_status().json()["token"]
        bh = {"Authorization": f"Bearer {bot_key}"}
        assert api.get("/bot/chats", headers=bh).status_code == 200
        denied(before.get("/bot/chats", headers=bh))
        chat = api.post("/chats/group", headers=bearer, json={"name":"Old barrier QA","member_ids":[bot["id"]]}).raise_for_status().json()["id"]
        hook = api.post(bot_path + "/webhooks", headers=admin_headers, json={"chat_id":chat,"name":"barrier"}).raise_for_status().json()["token"]
        hh = {"Authorization": f"Bearer {hook}"}
        body = {"event_id": "barrier-" + uuid4().hex, "text": "Synthetic probe only"}
        denied(before.post("/hooks/incoming", headers=hh, json=body))
        assert api.post("/hooks/incoming", headers=hh, json=body).status_code in (200, 201)
        print("PASS: verified old binary denied human login/active access/refresh/WS and bot/incoming tokens; new binary succeeds")


if __name__ == "__main__":
    main()
