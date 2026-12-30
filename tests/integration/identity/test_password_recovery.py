"""One-time password recovery, privilege boundaries and cross-worker session revocation."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from uuid import uuid4
from urllib.parse import urlparse

import httpx
import pytest
from websockets.exceptions import ConnectionClosed

from tests.support.api import ADMIN_PASSWORD, BASE_URL, REDIS_URL, auth
from tests.support.realtime import open_device, until_event


@pytest.fixture(autouse=True)
def isolated_issue_budget(client, admin_token, redis_client):
    redis_url, api_url = urlparse(REDIS_URL), urlparse(BASE_URL)
    if (redis_url.hostname not in ("127.0.0.1", "localhost") or redis_url.port in (None, 6379)
            or api_url.hostname not in ("127.0.0.1", "localhost") or api_url.port in (None, 80, 443, 8000)):
        yield
        return
    primary = client.get("/users/me", headers=auth(admin_token)).raise_for_status().json()
    key = f"password-reset:issue:issuer:{primary['id']}"
    redis_client.delete(key)
    try:
        yield
    finally:
        redis_client.delete(key)


def issue(client, headers, target, password=ADMIN_PASSWORD):
    return client.post(f"/admin/users/{target['id']}/password-reset",
                       headers=headers, json={"admin_password":password})


def redeem(client, user, code, new="new-pass-123!"):
    return client.post("/auth/reset-password", json={
        "username":user["username"],"code":code,"new_password":new,
    })


def login(client, user, password=None):
    response = client.post("/auth/login", json={"username":user["username"],"password":password or user["password"]})
    response.raise_for_status()
    return response.json()["access_token"],response.cookies.get("refresh_token")


def pong(device):
    device.send("ping:sync")
    for _ in range(10):
        if json.loads(device.recv(timeout=5))["type"] == "pong":
            return
    raise AssertionError("No heartbeat")


def closed(device):
    with pytest.raises(ConnectionClosed):
        while True:
            device.recv(timeout=5)


def test_recovery_reauth_reissue_and_revokes_two_workers(client, admin_token, make_user):
    user, outsider = make_user(), make_user()
    admin = auth(admin_token)
    assert issue(client, auth(outsider["token"]), user).status_code == 403
    assert issue(client, admin, user, "incorrect").status_code == 400
    primary = client.get("/users/me",headers=admin).raise_for_status().json()
    assert issue(client,admin,primary).status_code == 403
    bot=client.post("/admin/bots",headers=admin,json={"username":"resetbot_"+uuid4().hex[:8]}).raise_for_status().json()
    try:
        assert issue(client,admin,bot).status_code == 403
    finally:
        client.patch(f"/admin/bots/{bot['id']}/active",headers=admin,json={"active":False}).raise_for_status()
    first = issue(client,admin,user).raise_for_status()
    assert first.headers.get("cache-control") == "private, no-store"
    old_code = first.json()["code"]
    profile = client.get("/users/me", headers=auth(user)).raise_for_status().json()
    assert profile["recovery_pending"] and profile["recovery_requested_at"]
    assert profile["recovery_used_at"] is None
    other = client.get("/users/me", headers=auth(outsider)).raise_for_status().json()
    assert not other["recovery_pending"] and other["recovery_requested_at"] is None
    current = issue(client,admin,user).raise_for_status().json()
    code = current["code"]
    malformed = redeem(client,user,"unicode-☃")
    assert malformed.status_code == 422 and "unicode-☃" not in malformed.text
    invalid_password = client.post(f"/admin/users/{user['id']}/password-reset",headers=admin,json={"admin_password":"X"*129})
    assert invalid_password.status_code == 422 and "X"*129 not in invalid_password.text
    assert current["expires_in"] == 900 and code != old_code and code.startswith("msng_reset_")
    assert len(code) == len("msng_reset_") + 43
    assert redeem(client,user,old_code).status_code == 400
    too_short = redeem(client,user,code,new="short-test!")
    assert too_short.status_code == 422 and "short-test!" not in too_short.text
    too_long = redeem(client,user,code,new="я"*40)
    assert too_long.status_code == 422 and "я"*40 not in too_long.text
    invalid = redeem(client,{"username":"no_such_recovery_account"},code)
    assert invalid.status_code == 400 and code not in invalid.text
    assert code not in client.get("/admin/users",headers=admin,params={"q":user["username"]}).text

    with httpx.Client(base_url=os.getenv("SECOND_BASE_URL") or str(client.base_url),timeout=10) as second_api:
        access1, refresh1 = login(client,user)
        access2, refresh2 = login(second_api,user)
        with open_device(client,auth(access1)) as socket1, open_device(second_api,auth(access2)) as socket2:
            pong(socket1)
            pong(socket2)
            assert client.get("/users/me",headers=auth(user["token"])).status_code == 200
            assert redeem(client,user,code).status_code == 204
            closed(socket1)
            closed(socket2)
        for token in (user["token"],access1,access2):
            assert client.get("/users/me",headers=auth(token)).status_code == 401
        for refresh in (refresh1,refresh2):
            assert client.post("/auth/refresh",headers={"Cookie":f"refresh_token={refresh}"}).status_code == 401
        assert redeem(client,user,code).status_code == 400
        assert client.post("/auth/login",json={"username":user["username"],"password":user["password"]}).status_code == 401
        user["token"],_=login(client,user,"new-pass-123!")
        profile = client.get("/users/me",headers=auth(user["token"])).raise_for_status().json()
        assert profile["id"] == user["id"] and profile["recovery_used_at"]
        assert not profile["recovery_pending"]


def test_recovery_atomic_consume_and_actual_redis_ttl(client, admin_token, make_user, redis_client):
    # Only mutate exactly this newly created account's Redis record; no default or remote Redis.
    redis_url, api_url = urlparse(REDIS_URL), urlparse(BASE_URL)
    if (redis_url.hostname not in ("127.0.0.1","localhost") or redis_url.port in (None,6379)
            or api_url.hostname not in ("127.0.0.1","localhost") or api_url.port in (None,80,443,8000)):
        pytest.skip("Explicit disposable loopback test Redis required")
    user = make_user()
    admin = auth(admin_token)
    code = issue(client,admin,user).raise_for_status().json()["code"]
    key = f"password-reset:target:{user['id']}"
    raw = redis_client.get(key)
    assert raw and code not in raw and hashlib.sha256(code.encode("ascii")).hexdigest() in raw
    assert 0 < redis_client.ttl(key) <= 900
    redis_client.expire(key,0)
    assert redeem(client,user,code).status_code == 400
    code = issue(client,admin,user).raise_for_status().json()["code"]
    previous_raw = redis_client.get(key)
    def attempt(password):
        with httpx.Client(base_url=BASE_URL,timeout=12) as device:
            return redeem(device,user,code,password).status_code
    passwords = ("new-pass-one!","new-pass-two!")
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt,passwords))
    assert sorted(results) == [204,400], results
    assert not redis_client.exists(key)
    user["token"],_=login(client,user,passwords[results.index(204)])
    # Simulate Redis AOF rollback replaying a consumed record. PostgreSQL's
    # changed bcrypt fingerprint must reject it even with the same epoch.
    redis_client.set(key,previous_raw,ex=60)
    try:
        assert redeem(client,user,code).status_code == 400
    finally:
        redis_client.delete(key)


def test_recovery_invalidated_on_role_and_password_changes(client, admin_token, make_user):
    admin = auth(admin_token)
    issuer,target = make_user(),make_user()
    def change_role(user,role):
        client.patch(f"/admin/users/{user['id']}/role",headers=admin,json={"role":role}).raise_for_status()
    change_role(issuer,"admin")
    issuer_headers = auth(issuer["token"])
    primary=client.get("/users/me",headers=admin).raise_for_status().json()
    assert issue(client,issuer_headers,primary,issuer["password"]).status_code == 403
    try:
        assert issue(client,issuer_headers,target,issuer["password"]).status_code == 403
        change_role(issuer,"member")
        change_role(issuer,"admin")
        assert issue(client,issuer_headers,target,issuer["password"]).status_code == 403

        code = issue(client,admin,target).raise_for_status().json()["code"]
        change_role(target,"admin")
        change_role(target,"member")
        assert redeem(client,target,code).status_code == 400

        code = issue(client,admin,target).raise_for_status().json()["code"]
        client.patch(f"/admin/users/{target['id']}/active",headers=admin,json={"active":False}).raise_for_status()
        assert issue(client,admin,target).status_code == 403
        client.patch(f"/admin/users/{target['id']}/active",headers=admin,json={"active":True}).raise_for_status()
        assert redeem(client,target,code).status_code == 400
        target["token"],_=login(client,target)

        code = issue(client,admin,target).raise_for_status().json()["code"]
        client.post("/auth/change-password",headers=auth(target["token"]),json={
            "old_password":target["password"],"new_password":"changed-pass-123!",
        }).raise_for_status()
        target["token"],_=login(client,target,"changed-pass-123!")
        assert redeem(client,target,code).status_code == 400

        # Administrative revocation of a compromised target also cancels
        # outstanding codes, even after the target signs in again.
        code = issue(client,admin,target).raise_for_status().json()["code"]
        client.post(f"/admin/users/{target['id']}/revoke-sessions",headers=admin).raise_for_status()
        target["token"],_=login(client,target,"changed-pass-123!")
        assert redeem(client,target,code).status_code == 400
    finally:
        change_role(issuer,"member")
        change_role(target,"member")


def test_private_recovery_notification_and_cancellation(client, admin_token, make_user):
    user, outsider = make_user(), make_user()
    admin = auth(admin_token)
    with open_device(client, auth(user)) as device, open_device(client, auth(outsider)) as other:
        pong(device)
        pong(other)
        code = issue(client, admin, user).raise_for_status().json()["code"]
        event = until_event(device, "password_recovery_requested")
        assert event["user_id"] == user["id"] and code not in json.dumps(event)
        other.send("ping:sync")
        while True:
            event = json.loads(other.recv(timeout=5))
            assert not event["type"].startswith("password_recovery_")
            if event["type"] == "pong":
                break
        assert client.delete("/auth/password-reset", headers=auth(outsider)).status_code == 204
        assert client.get("/users/me", headers=auth(user)).raise_for_status().json()["recovery_pending"]
        assert client.delete("/auth/password-reset", headers=auth(user)).status_code == 204
        assert until_event(device, "password_recovery_cancelled")["user_id"] == user["id"]
        assert redeem(client, user, code).status_code == 400
        profile = client.get("/users/me", headers=auth(user)).raise_for_status().json()
        assert not profile["recovery_pending"] and profile["recovery_requested_at"] and not profile["recovery_used_at"]
        assert client.delete("/auth/password-reset", headers=auth(user)).status_code == 204
        replacement = issue(client, admin, user).raise_for_status().json()["code"]
        assert replacement != code
