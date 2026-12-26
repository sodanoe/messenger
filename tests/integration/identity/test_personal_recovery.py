"""Personal recovery never requires an owner or exposes codes to another account."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx

from tests.support.api import BASE_URL, auth
from tests.integration.identity.test_password_recovery import login, redeem, closed, pong
from tests.support.realtime import open_device

PATH = "/auth/recovery-codes"


def generate(client, user, password=None):
    return client.post(PATH, headers=auth(user), json={"password": password or user["password"]})


def status(client, user):
    return client.get(PATH, headers=auth(user)).raise_for_status().json()


def revoke(client, user):
    return client.request("DELETE", PATH, headers=auth(user), json={"password": user["password"]})


def test_personal_codes_private_rotate_cancel_and_recover(client, admin_token, make_user):
    user, outsider = make_user(), make_user()
    assert client.get(PATH, headers=auth(admin_token)).status_code == 403
    assert client.post(PATH, headers=auth(admin_token), json={"password":"not-a-password"}).status_code == 403
    assert status(client, user) == {"count": 0, "expires_at": None}
    assert generate(client, user, "incorrect").status_code == 400
    first = generate(client, user).raise_for_status()
    assert first.headers.get("cache-control") == "private, no-store"
    payload = first.json()
    codes = payload["codes"]
    assert len(set(codes)) == payload["count"] == 5
    assert all(code.startswith("msng_saved_") and len(code) == 54 for code in codes)
    assert 364 < (datetime.fromisoformat(payload["expires_at"]) - datetime.now(timezone.utc)).total_seconds() / 86400 <= 365
    assert status(client, user) == {"count": 5, "expires_at": payload["expires_at"]}
    assert status(client, outsider) == {"count": 0, "expires_at": None}
    assert redeem(client, outsider, codes[0]).status_code == 400
    second = generate(client, user).raise_for_status().json()["codes"]
    assert not set(second) & set(codes)
    assert redeem(client, user, codes[0]).status_code == 400
    assert revoke(client, user).raise_for_status().json() == {"count": 0, "expires_at": None}
    assert redeem(client, user, second[0]).status_code == 400
    third = generate(client, user).raise_for_status().json()["codes"]
    old_token, old_refresh = login(client, user)
    with open_device(client, auth(old_token)) as device:
        pong(device)
        def attempt(item):
            code, password = item
            with httpx.Client(base_url=BASE_URL,timeout=12) as other:
                return redeem(other, user, code, password).status_code
        passwords = ["personally-recovered-a!", "personally-recovered-b!"]
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(attempt, zip(third[:2], passwords)))
        assert sorted(outcomes) == [204, 400]
        closed(device)
    assert client.get("/users/me", headers=auth(old_token)).status_code == 401
    assert client.post("/auth/refresh",headers={"Cookie":f"refresh_token={old_refresh}"}).status_code == 401
    user["password"] = passwords[outcomes.index(204)]
    user["token"], _ = login(client, user)
    assert status(client, user) == {"count": 0, "expires_at": None}
    assert redeem(client, user, third[2]).status_code == 400
    assert client.get("/users/me",headers=auth(user)).raise_for_status().json()["recovery_used_at"]


def test_personal_codes_invalidated_on_password_and_roles(client, admin_token, make_user):
    user = make_user()
    codes = generate(client, user).raise_for_status().json()["codes"]
    new = "changed-personal-password!"
    client.post("/auth/change-password", headers=auth(user), json={
        "old_password":user["password"], "new_password":new,
    }).raise_for_status()
    user["password"] = new
    user["token"], _ = login(client, user)
    assert status(client, user)["count"] == 0
    assert redeem(client, user, codes[0]).status_code == 400
    codes = generate(client, user).raise_for_status().json()["codes"]
    admin = auth(admin_token)
    role_path = f"/admin/users/{user['id']}/role"
    client.patch(role_path,headers=admin,json={"role":"admin"}).raise_for_status()
    try:
        assert status(client, user)["count"] == 0
        assert redeem(client, user, codes[0]).status_code == 400
        # Delegated administrators can recover with a personally created
        # credential, but never issue another account's recovery codes.
        codes = generate(client, user).raise_for_status().json()["codes"]
        password = "recovered-delegate-password!"
        assert redeem(client, user, codes[0], password).status_code == 204
        user["password"] = password
        user["token"], _ = login(client, user)
        assert status(client, user)["count"] == 0
    finally:
        client.patch(role_path,headers=admin,json={"role":"member"}).raise_for_status()
