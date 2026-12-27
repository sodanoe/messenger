"""Synthetic TOTP enrollment by DB fixture; only on the opt-in disposable runner.

There is deliberately no enrollment HTTP endpoint in phase 1. This test never
uses a primary administrator's factor or real data.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import secrets
from uuid import uuid4

import httpx
import pyotp
import pytest

from tests.local.guard import require_local_qa


@pytest.fixture
def synthetic_factor(local_client, local_admin, request):
    require_local_qa(os.environ)
    invite = local_client.post("/auth/invite", headers={"Authorization": f"Bearer {local_admin}"}).raise_for_status().json()["code"]
    username, password = "qa_totp_" + secrets.token_hex(5), secrets.token_hex(16)
    token = local_client.post("/auth/register", json={
        "username": username, "password": password, "invite_code": invite,
    }).raise_for_status().json()["access_token"]
    uid = local_client.get("/users/me", headers={"Authorization": f"Bearer {token}"}).raise_for_status().json()["id"]
    seed, credential_id = pyotp.random_base32(), str(uuid4())
    backups = ["msng_2fa_" + secrets.token_urlsafe(24) for _ in range(getattr(request, "param", 3))]

    async def seed_database():
        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from redis.asyncio import Redis

        from app.crypto.totp import backup_digest, encrypt_seed
        from app.models.totp import TotpBackupCode, TotpCredential
        from app.models.user import User
        from app.services.session_store import SessionStore

        engine = create_async_engine(os.environ["DATABASE_URL"], hide_parameters=True)
        try:
            async with async_sessionmaker(engine)() as db:
                user = await db.scalar(select(User).where(User.id == uid).with_for_update())
                assert user.username == username and username.startswith("qa_totp_") and not user.is_bot
                user.auth_epoch += 1
                user.factor_session_epoch += 1
                db.add(TotpCredential(user_id=uid, credential_id=credential_id, revision=str(uuid4()),
                                      ciphertext=encrypt_seed(uid, credential_id, seed), last_step=0))
                await db.flush()
                db.add_all([TotpBackupCode(credential_id=credential_id, digest=backup_digest(uid, credential_id, code)) for code in backups])
                async with Redis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis:
                    await SessionStore(redis).revoke_all(uid)
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(seed_database())
    # No cleanup endpoint is required to mutate factors; entire stack is destroyed.
    return {"uid": uid, "username": username, "password": password, "seed": seed, "backups": backups}


def login(base: str, account: dict):
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
        response = client.post("/auth/login", json={"username": account["username"], "password": account["password"]})
        assert response.status_code == 202
        assert "set-cookie" not in response.headers
        assert set(response.json()) == {"mfa_required", "login_ticket", "expires_in"}
        assert response.json()["mfa_required"] is True
        assert client.post("/auth/refresh").status_code == 401
        assert client.post("/auth/ws/ticket").status_code == 401
        return response.json()["login_ticket"]


def complete(base: str, ticket: str, code: str, method="totp"):
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
        return client.post("/auth/login/totp", json={"login_ticket": ticket, "method": method, "code": code})


def test_totp_password_stage_legacy_v1_and_replay(synthetic_factor):
    base = os.environ["BASE_URL"]
    legacy = base.removesuffix("/api/v1")
    account = synthetic_factor
    challenge = login(legacy, account)
    assert complete(base, challenge, account["backups"][0], "backup").status_code == 401
    result = complete(legacy, challenge, account["backups"][0], "backup")
    assert result.status_code == 200 and "Path=/auth" in result.headers["set-cookie"]
    assert complete(legacy, challenge, account["backups"][1], "backup").status_code == 401
    challenge = login(base, account)
    assert complete(base, challenge, account["backups"][0], "backup").status_code == 401
    result = complete(base, challenge, account["backups"][1], "backup")
    assert result.status_code == 200 and "Path=/api/v1/auth" in result.headers["set-cookie"]


def test_totp_concurrent_second_factor_across_workers(synthetic_factor):
    base, second = os.environ["BASE_URL"], os.environ["SECOND_BASE_URL"]
    account = synthetic_factor
    challenge = login(base, account)
    with ThreadPoolExecutor(max_workers=2) as executor:
        one = executor.submit(complete, base, challenge, account["backups"][0], "backup")
        two = executor.submit(complete, second, challenge, account["backups"][0], "backup")
        assert sorted([one.result().status_code, two.result().status_code]) == [200, 401]
    # The durable backup consume is not a property of the ticket alone.
    new_challenge = login(second, account)
    assert complete(base, new_challenge, account["backups"][0], "backup").status_code == 401


def test_totp_step_replay_across_fresh_tickets(synthetic_factor):
    base, second = os.environ["BASE_URL"], os.environ["SECOND_BASE_URL"]
    account = synthetic_factor
    code = pyotp.TOTP(account["seed"]).now()
    challenge = login(base, account)
    result = complete(second, challenge, code)
    assert result.status_code == 200
    challenge = login(second, account)
    assert complete(base, challenge, code).status_code == 401


def test_totp_revoke_others_and_cancel_stale_ticket(synthetic_factor):
    base = os.environ["BASE_URL"]
    account = synthetic_factor
    ticket = login(base, account)
    result = complete(base, ticket, account["backups"][0], "backup")
    assert result.status_code == 200
    headers = {"Authorization": f"Bearer {result.json()['access_token']}"}
    stale = login(base, account)
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
        assert client.post("/auth/sessions/revoke-others", headers=headers).status_code == 204
        assert complete(base, stale, account["backups"][1], "backup").status_code == 401
        cancelled = login(base, account)
        assert client.post("/auth/login/totp/cancel", json={"login_ticket": cancelled}).status_code == 204
        assert complete(base, cancelled, account["backups"][1], "backup").status_code == 401


def test_totp_password_change_preserves_factor_and_invalidates_ticket(synthetic_factor):
    base = os.environ["BASE_URL"]
    account = synthetic_factor
    result = complete(base, login(base, account), account["backups"][0], "backup")
    assert result.status_code == 200
    headers = {"Authorization": f"Bearer {result.json()['access_token']}"}
    stale = login(base, account)
    new_password = secrets.token_hex(16)
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
        response = client.post("/auth/change-password", headers=headers, json={
            "old_password": account["password"], "new_password": new_password,
            "mfa_method": "totp", "mfa_code": pyotp.TOTP(account["seed"]).now(),
        })
        assert response.status_code == 204
        assert complete(base, stale, account["backups"][1], "backup").status_code == 401
        assert client.get("/users/me", headers=headers).status_code == 401
    fresh = login(base, account | {"password": new_password})
    assert complete(base, fresh, account["backups"][1], "backup").status_code == 200


def test_totp_role_aba_invalidates_password_verified_ticket(synthetic_factor, local_client, local_admin):
    base = os.environ["BASE_URL"]
    account = synthetic_factor
    stale = login(base, account)
    headers = {"Authorization": f"Bearer {local_admin}"}
    for role in ("admin", "member"):
        assert local_client.patch(f"/admin/users/{account['uid']}/role", headers=headers, json={"role": role}).status_code == 200
    assert complete(base, stale, account["backups"][0], "backup").status_code == 401
    fresh = login(base, account)
    assert complete(base, fresh, account["backups"][0], "backup").status_code == 200


def test_totp_password_stage_does_not_create_redis_session(synthetic_factor):
    from redis import Redis

    require_local_qa(os.environ)
    account = synthetic_factor
    base = os.environ["BASE_URL"]
    with Redis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis:
        uid = account["uid"]
        before = set(redis.scan_iter(match=f"refresh:{uid}:*"))
        assert redis.zcard(f"session:index:{uid}") == 0
        challenge = login(base, account)
        assert before == set(redis.scan_iter(match=f"refresh:{uid}:*"))
        assert redis.zcard(f"session:index:{uid}") == 0
        assert complete(base, challenge, account["backups"][0], "backup").status_code == 200
        assert redis.zcard(f"session:index:{uid}") == 1


def register_unenrolled(local_client, local_admin):
    invite = local_client.post("/auth/invite", headers={"Authorization": f"Bearer {local_admin}"}).raise_for_status().json()["code"]
    username, password = "qa_totp_" + secrets.token_hex(5), secrets.token_hex(16)
    token = local_client.post("/auth/register", json={
        "username": username, "password": password, "invite_code": invite,
    }).raise_for_status().json()["access_token"]
    return {"username": username, "password": password, "headers": {"Authorization": f"Bearer {token}"}}


def test_totp_enrollment_is_optional_and_confirmed(local_client, local_admin):
    require_local_qa(os.environ)
    account = register_unenrolled(local_client, local_admin)
    headers = account["headers"]
    status = local_client.get("/auth/totp", headers=headers).raise_for_status().json()
    assert not status["enabled"] and status["enrollment_available"]
    assert local_client.post("/auth/totp/setup", headers=headers, json={"password": "wrong", "purpose": "enable"}).status_code == 400
    old = local_client.post("/auth/totp/setup", headers=headers, json={
        "password": account["password"], "purpose": "enable",
    }).raise_for_status().json()
    assert not local_client.get("/auth/totp", headers=headers).raise_for_status().json()["enabled"]
    fresh = local_client.post("/auth/totp/setup", headers=headers, json={
        "password": account["password"], "purpose": "enable",
    }).raise_for_status().json()
    assert len(set(fresh["backup_codes"])) == 10
    assert local_client.post("/auth/totp/confirm", headers=headers, json={
        "setup_ticket": old["setup_ticket"], "acknowledged": True, "code": pyotp.TOTP(old["seed"]).now(),
    }).status_code == 401
    assert local_client.post("/auth/totp/confirm", headers=headers, json={
        "setup_ticket": fresh["setup_ticket"], "acknowledged": True, "code": pyotp.TOTP(fresh["seed"]).now(),
    }).status_code == 204
    assert local_client.get("/users/me", headers=headers).status_code == 401
    ticket = login(os.environ["BASE_URL"], account)
    opened = complete(os.environ["BASE_URL"], ticket, fresh["backup_codes"][0], "backup")
    assert opened.status_code == 200
    bearer = {"Authorization": f"Bearer {opened.json()['access_token']}"}
    result = local_client.get("/auth/totp", headers=bearer).raise_for_status().json()
    assert result["enabled"] and result["backup_count"] == 9
    assert "seed" not in result and "backup_codes" not in result
    assert local_client.post("/auth/totp/disable", headers=bearer, json={"password": account["password"]}).status_code == 403
    assert local_client.post("/auth/change-password", headers=bearer, json={
        "old_password": account["password"], "new_password": secrets.token_hex(16),
    }).status_code == 403


@pytest.mark.parametrize("synthetic_factor", [1], indirect=True)
def test_last_backup_is_recovery_only_and_restart_atomic_replacement(synthetic_factor):
    base, second = os.environ["BASE_URL"], os.environ["SECOND_BASE_URL"]
    account = synthetic_factor
    challenge = login(base, account)
    first = complete(base, challenge, account["backups"][0], "backup")
    assert first.status_code == 202
    old = first.json()
    assert old["recovery_required"] and "access_token" not in old and "set-cookie" not in first.headers
    # Loss/reload of the response does not consume the last backup code.
    challenge = login(second, account)
    response = complete(second, challenge, account["backups"][0], "backup")
    assert response.status_code == 202 and "set-cookie" not in response.headers
    current = response.json()
    assert current["setup_ticket"] != old["setup_ticket"]
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
        assert client.get("/users/me", headers={"Authorization": "Bearer " + current["setup_ticket"]}).status_code == 401
        assert client.post("/auth/refresh").status_code == 401
        assert client.post("/auth/ws/ticket", headers={"Authorization": "Bearer " + current["setup_ticket"]}).status_code == 401
        assert client.post("/auth/totp/recovery/confirm", json={
            "setup_ticket": old["setup_ticket"], "acknowledged": True, "action": "replace", "code": pyotp.TOTP(old["seed"]).now(),
        }).status_code == 401
    payload = {"setup_ticket": current["setup_ticket"], "acknowledged": True, "action": "replace",
               "code": pyotp.TOTP(current["seed"]).now()}
    def confirm(url):
        with httpx.Client(base_url=url, timeout=15, trust_env=False) as client:
            return client.post("/auth/totp/recovery/confirm", json=payload).status_code
    with ThreadPoolExecutor(max_workers=2) as executor:
        one, two = executor.submit(confirm, base), executor.submit(confirm, second)
        assert sorted([one.result(), two.result()]) == [204, 401]
    challenge = login(base, account)
    assert complete(base, challenge, account["backups"][0], "backup").status_code == 401
    # New codes were provided to the caller BEFORE the commit, so a dropped
    # successful confirmation response does not strand the account.
    assert complete(base, challenge, current["backup_codes"][0], "backup").status_code == 200


@pytest.mark.parametrize("synthetic_factor", [1], indirect=True)
def test_last_backup_explicit_disable_requires_ack_and_proof(synthetic_factor):
    base = os.environ["BASE_URL"]
    account = synthetic_factor
    response = complete(base, login(base, account), account["backups"][0], "backup")
    assert response.status_code == 202
    proof = response.json()["setup_ticket"]
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
        assert client.post("/auth/totp/recovery/confirm", json={
            "setup_ticket": proof, "action": "disable", "acknowledged": False,
        }).status_code == 422
        assert client.post("/auth/totp/recovery/confirm", json={
            "setup_ticket": proof, "action": "disable", "acknowledged": True,
        }).status_code == 204
        assert client.post("/auth/totp/recovery/confirm", json={
            "setup_ticket": proof, "action": "disable", "acknowledged": True,
        }).status_code == 401
        result = client.post("/auth/login", json={"username": account["username"], "password": account["password"]})
        assert result.status_code == 200 and result.json()["access_token"]


def test_backup_rotation_ack_keeps_old_until_commit_and_revokes(synthetic_factor):
    base = os.environ["BASE_URL"]
    account = synthetic_factor
    result = complete(base, login(base, account), account["backups"][0], "backup")
    assert result.status_code == 200
    headers = {"Authorization": f"Bearer {result.json()['access_token']}"}
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
        pending = client.post("/auth/totp/setup", headers=headers, json={
            "password": account["password"], "purpose": "rotate", "method": "backup", "code": account["backups"][1],
        }).raise_for_status().json()
        assert pending["seed"] is None and len(set(pending["backup_codes"])) == 10
        status = client.get("/auth/totp", headers=headers).raise_for_status().json()
        assert status["backup_count"] == 1 and status["last_backup_recovery_only"]
        assert client.post("/auth/totp/confirm", headers=headers, json={
            "setup_ticket": pending["setup_ticket"], "acknowledged": False,
        }).status_code == 422
        assert client.post("/auth/totp/confirm", headers=headers, json={
            "setup_ticket": pending["setup_ticket"], "acknowledged": True,
        }).status_code == 204
        assert client.get("/users/me", headers=headers).status_code == 401
    challenge = login(base, account)
    assert complete(base, challenge, account["backups"][2], "backup").status_code == 401
    assert complete(base, challenge, pending["backup_codes"][0], "backup").status_code == 200


def test_factor_epoch_blocks_old_http_refresh_ticket_and_open_socket_after_redis_rollback(local_client, local_admin):
    """Real disposable DB/Redis and both API workers, intentionally missed revoke.

    Only this synthetic user's captured Redis keys are restored, never a
    database-wide snapshot or real account. Confirmation uses the actual
    service in the test process solely to suppress its revoke notification.
    """
    from unittest.mock import AsyncMock, patch
    from redis import Redis
    from redis.asyncio import Redis as AsyncRedis
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from websockets.exceptions import ConnectionClosed, InvalidStatus
    from websockets.sync.client import connect

    from app.core.jwt import decode_access_token_with_epoch
    from app.services.session_store import index_key, meta_key, refresh_key, scan_key, version_key
    from app.services.totp_management_service import TotpManagementService

    require_local_qa(os.environ)
    base, second = os.environ["BASE_URL"], os.environ["SECOND_BASE_URL"]
    admin_headers = {"Authorization": f"Bearer {local_admin}"}
    invite = local_client.post("/auth/invite", headers=admin_headers).raise_for_status().json()["code"]
    username, password = "qa_epoch_" + secrets.token_hex(6), secrets.token_hex(16)
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as api, httpx.Client(base_url=second, timeout=15, trust_env=False) as peer:
        registration = api.post("/auth/register", json={"username": username, "password": password, "invite_code": invite}).raise_for_status()
        old_access = registration.json()["access_token"]
        old_refresh = registration.cookies.get("refresh_token")
        uid, sid, epoch = decode_access_token_with_epoch(old_access)
        assert old_refresh and epoch == 0
        old_headers = {"Authorization": f"Bearer {old_access}"}
        assert api.get("/users/me", headers=old_headers).status_code == 200
        setup = api.post("/auth/totp/setup", headers=old_headers, json={"password":password, "purpose":"enable"}).raise_for_status().json()
        chat = api.post("/chats/group", headers=admin_headers, json={"name":"Synthetic factor epoch test", "member_ids":[uid]}).raise_for_status().json()["id"]
        live_ticket = peer.post("/auth/ws/ticket", headers=old_headers).raise_for_status().json()["ticket"]
        saved_ticket = peer.post("/auth/ws/ticket", headers=old_headers).raise_for_status().json()["ticket"]
        keyset = [version_key(uid), refresh_key(uid, sid), index_key(uid), meta_key(uid, sid), scan_key(uid), f"ws:ticket:{saved_ticket}"]
        url = second.replace("http://", "ws://", 1) + "/ws?ticket=" + live_ticket

        async def confirm_without_revoke_notification():
            engine = create_async_engine(os.environ["DATABASE_URL"], hide_parameters=True)
            try:
                async with async_sessionmaker(engine, expire_on_commit=False)() as db, AsyncRedis.from_url(os.environ["REDIS_URL"], decode_responses=True) as redis:
                    with patch("app.services.totp_management_service.publish", AsyncMock()) as missed:
                        await TotpManagementService(db, redis).confirm(
                            setup["setup_ticket"], pyotp.TOTP(setup["seed"]).now(), "v1", "127.0.0.1",
                            uid=uid, sid=sid, factor_epoch=epoch, prelimited=True,
                        )
                        assert missed.await_count == 2  # local test only: both security update and revoke dropped
            finally:
                await engine.dispose()

        with Redis.from_url(os.environ["REDIS_URL"], decode_responses=False) as redis, connect(url, open_timeout=10, close_timeout=2) as old_socket:
            old_socket.send("ping:sync")
            # Consume initial notifications and ensure the pre-enrollment socket was actually authorized.
            import json
            for _ in range(20):
                frame = json.loads(old_socket.recv(timeout=5))
                if frame.get("type") == "pong":
                    break
            else:
                raise AssertionError("Synthetic old socket did not answer heartbeat")
            snapshots = [(key, redis.dump(key), redis.pttl(key)) for key in keyset]
            assert snapshots[1][1] is not None
            asyncio.run(confirm_without_revoke_notification())
            # Roll back only captured synthetic session metadata, exactly reproducing
            # a lost Redis revocation without undoing the committed PostgreSQL factor.
            with redis.pipeline(transaction=True) as pipe:
                for key, blob, ttl in snapshots:
                    if blob is None:
                        pipe.delete(key)
                    else:
                        pipe.restore(key, max(ttl, 1) if ttl >= 0 else 0, blob, replace=True)
                pipe.execute()
            assert redis.get(refresh_key(uid, sid)) == (redis.get(version_key(uid)) or b"1")
            for client in (api, peer):
                assert client.get("/users/me", headers=old_headers).status_code == 401
                assert client.post("/auth/refresh", headers={"Cookie":f"refresh_token={old_refresh}"}).status_code == 401
            stale_url = second.replace("http://", "ws://", 1) + "/ws?ticket=" + saved_ticket
            with pytest.raises(InvalidStatus):
                with connect(stale_url, open_timeout=10, close_timeout=2):
                    pass
            # Actual egress on the old socket after rollback. No further heartbeat
            # is sent, and the revoke Pub/Sub signal was deliberately missed.
            api.post(f"/chats/{chat}/messages", headers=admin_headers, json={"content":"synthetic private post-epoch"}).raise_for_status()
            with pytest.raises(ConnectionClosed):
                while True:
                    event = json.loads(old_socket.recv(timeout=5))
                    assert event.get("type") != "new_message", "Old epoch disclosed post-enrollment event"

        challenge = api.post("/auth/login", json={"username":username, "password":password}).raise_for_status()
        assert challenge.status_code == 202
        result = complete(second, challenge.json()["login_ticket"], setup["backup_codes"][0], "backup")
        assert result.status_code == 200
        access = result.json()["access_token"]
        assert decode_access_token_with_epoch(access)[2] == 1
        assert api.get("/users/me", headers={"Authorization":f"Bearer {access}"}).status_code == 200


@pytest.mark.parametrize("synthetic_factor", [1], indirect=True)
def test_parent_login_cancel_recovery_exact_scope_and_race(synthetic_factor):
    """Cancel before or after recovery commit, with matching proof only."""
    base, second = os.environ["BASE_URL"], os.environ["SECOND_BASE_URL"]
    account = synthetic_factor
    code = account["backups"][0]

    def cancel_parent(ticket):
        with httpx.Client(base_url=second, timeout=15, trust_env=False) as client:
            return client.post("/auth/login/totp/cancel", json={"login_ticket":ticket}).status_code

    def cancel_proof(proof):
        with httpx.Client(base_url=second, timeout=15, trust_env=False) as client:
            return client.post("/auth/totp/recovery/cancel", json={"setup_ticket":proof}).status_code

    def confirm(proof):
        with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
            return client.post("/auth/totp/recovery/confirm", json={
                "setup_ticket": proof, "action":"disable", "acknowledged":True,
            }).status_code

    before = login(base, account)
    assert cancel_parent(before) == 204
    assert complete(base, before, code, "backup").status_code == 401
    raced = login(base, account)
    with ThreadPoolExecutor(max_workers=2) as pool:
        recovery = pool.submit(complete, base, raced, code, "backup")
        cancel = pool.submit(cancel_parent, raced)
        response = recovery.result()
        assert cancel.result() == 204
        assert response.status_code in (202, 401)
    if response.status_code == 202:
        assert confirm(response.json()["setup_ticket"]) == 401
    earlier = login(base, account)
    pending = complete(base, earlier, code, "backup")
    assert pending.status_code == 202
    # Fresh password stage replaces the parent login ticket but not the
    # pending recovery until a new last-code proof is actually prepared.
    replaced_parent = login(base, account)
    assert cancel_parent(earlier) == 204
    assert confirm(pending.json()["setup_ticket"]) == 401
    next_pending = complete(base, replaced_parent, code, "backup")
    assert next_pending.status_code == 202
    newest_parent = login(base, account)
    newest = complete(base, newest_parent, code, "backup")
    assert newest.status_code == 202
    assert cancel_parent(replaced_parent) == 204
    assert cancel_proof(next_pending.json()["setup_ticket"]) == 204
    assert confirm(next_pending.json()["setup_ticket"]) == 401
    with httpx.Client(base_url=second, timeout=15, trust_env=False) as client:
        wrong_prefix = second.removesuffix("/api/v1") + "/auth/totp/recovery/cancel"
        assert client.post(wrong_prefix, json={"setup_ticket":newest.json()["setup_ticket"]}).status_code == 204
    assert confirm(newest.json()["setup_ticket"]) == 204


@pytest.mark.parametrize("synthetic_factor", [1], indirect=True)
def test_recovery_cancel_exact_proof_leaves_last_backup_resumable(synthetic_factor):
    base, second = os.environ["BASE_URL"], os.environ["SECOND_BASE_URL"]
    account = synthetic_factor
    code = account["backups"][0]
    response = complete(base, login(base, account), code, "backup")
    assert response.status_code == 202
    proof = response.json()["setup_ticket"]
    payload = {"setup_ticket":proof, "acknowledged":True, "action":"disable"}
    with httpx.Client(base_url=second, timeout=15, trust_env=False) as client:
        wrong_audience = second.removesuffix("/api/v1") + "/auth/totp/recovery/cancel"
        assert client.post(wrong_audience, json={"setup_ticket":proof}).status_code == 204
        # Exact cancel, no token/cookie, then duplicate cancel idempotent.
        for _ in range(2):
            cancelled = client.post("/auth/totp/recovery/cancel", json={"setup_ticket":proof})
            assert cancelled.status_code == 204 and "set-cookie" not in cancelled.headers
        assert client.post("/auth/totp/recovery/confirm", json=payload).status_code == 401
    resumed = complete(base, login(base, account), code, "backup")
    assert resumed.status_code == 202
    assert resumed.json()["setup_ticket"] != proof


def test_setup_cancel_requires_own_sid(local_client, local_admin):
    base, second = os.environ["BASE_URL"], os.environ["SECOND_BASE_URL"]
    admin_headers = {"Authorization":f"Bearer {local_admin}"}
    invite = local_client.post("/auth/invite", headers=admin_headers).raise_for_status().json()["code"]
    username, password = "qa_setup_cancel_" + secrets.token_hex(4), secrets.token_hex(16)
    with httpx.Client(base_url=base, timeout=15, trust_env=False) as api, httpx.Client(base_url=second, timeout=15, trust_env=False) as other:
        first = api.post("/auth/register", json={"username":username, "password":password, "invite_code":invite}).raise_for_status().json()
        sibling = other.post("/auth/login", json={"username":username, "password":password}).raise_for_status().json()
        owner = {"Authorization":f"Bearer {first['access_token']}"}
        sibling_headers = {"Authorization":f"Bearer {sibling['access_token']}"}
        setup = api.post("/auth/totp/setup", headers=owner, json={"password":password,"purpose":"enable"}).raise_for_status().json()
        proof = {"setup_ticket":setup["setup_ticket"]}
        # Wrong SID and recovery-only endpoint cannot cancel authenticated setup.
        assert other.post("/auth/totp/cancel", headers=sibling_headers, json=proof).status_code == 204
        assert other.post("/auth/totp/recovery/cancel", json=proof).status_code == 204
        # Confirm must still be possible; then next setup is tested separately.
        assert api.post("/auth/totp/confirm", headers=owner, json=proof | {"acknowledged":True,"code":pyotp.TOTP(setup["seed"]).now()}).status_code == 204
        result = complete(base, login(base, {"username":username,"password":password}), setup["backup_codes"][0], "backup")
        owner = {"Authorization":f"Bearer {result.json()['access_token']}"}
        replacement = api.post("/auth/totp/setup", headers=owner, json={
            "password":password,"purpose":"replace","method":"backup","code":setup["backup_codes"][1],
        }).raise_for_status().json()
        proof = {"setup_ticket":replacement["setup_ticket"]}
        assert other.post("/auth/totp/cancel", headers=owner, json=proof).status_code == 204
        assert api.post("/auth/totp/confirm", headers=owner, json=proof | {"acknowledged":True,"code":pyotp.TOTP(replacement["seed"]).now()}).status_code == 401
        assert api.get("/auth/totp", headers=owner).raise_for_status().json()["enabled"]


def test_real_preflight_enrolled_only_wrong_key_and_corrupt_row(synthetic_factor):
    """Actual disposable PostgreSQL reads; wrong key and one corrupted factor."""
    from unittest.mock import patch
    from sqlalchemy import select, update
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from app.core.config import settings
    from app.models.totp import TotpCredential
    from app.routers.health import check_totp_keys

    require_local_qa(os.environ)
    uid = synthetic_factor["uid"]

    async def exercise():
        engine = create_async_engine(os.environ["DATABASE_URL"], hide_parameters=True)
        try:
            async with async_sessionmaker(engine)() as db:
                await check_totp_keys(db, full=True)
                wrong = "fe" * 32 if settings.CRYPTO_KEY != "fe" * 32 else "ed" * 32
                with patch.object(settings, "CRYPTO_KEY", wrong):
                    with pytest.raises(RuntimeError, match="TOTP factor sample"):
                        await check_totp_keys(db)
                    with pytest.raises(RuntimeError, match="enrolled TOTP factor"):
                        await check_totp_keys(db, full=True)
                original = await db.scalar(select(TotpCredential.ciphertext).where(TotpCredential.user_id == uid))
                assert original
                # Only this synthetic fixture's row, and roll it back afterward.
                try:
                    await db.execute(update(TotpCredential).where(TotpCredential.user_id == uid).values(ciphertext="v1:invalid"))
                    with pytest.raises(RuntimeError, match="enrolled TOTP factor"):
                        await check_totp_keys(db, full=True)
                finally:
                    await db.rollback()
                await check_totp_keys(db, full=True)
        finally:
            await engine.dispose()

    asyncio.run(exercise())
