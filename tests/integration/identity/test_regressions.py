"""Targeted acceptance regressions."""
from tests.support.api import auth

def test_parallel_invite_single_use(client, admin_token):
    import uuid
    from concurrent.futures import ThreadPoolExecutor

    code = client.post("/auth/invite", headers=auth({"token": admin_token})).json()[
        "code"
    ]

    def register(_):
        return client.post(
            "/auth/register",
            json={
                "username": uuid.uuid4().hex,
                "invite_code": code,
                "password": "Testpass123!",
            },
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(register, range(4)))
    for r in results:
        if r.status_code == 200:
            client.delete(
                "/users/me", headers=auth({"token": r.json()["access_token"]})
            )
    assert sorted(r.status_code for r in results) == [200, 400, 400, 400]


def test_logout_invalidates_access_token(client, make_user):
    a = make_user()
    refresh = client.cookies.get("refresh_token")
    assert (
        client.post(
            "/auth/logout", headers={"Cookie": "refresh_token=" + refresh}
        ).status_code
        == 204
    )
    assert client.get("/users/me", headers=auth(a)).status_code == 401
    assert (
        client.post(
            "/auth/refresh", headers={"Cookie": "refresh_token=" + refresh}
        ).status_code
        == 401
    )
    a["token"] = client.post(
        "/auth/login", json={"username": a["username"], "password": a["password"]}
    ).json()["access_token"]


def test_password_change_invalidates_other_sessions(client, make_user):
    user = make_user()
    other = client.post(
        "/auth/login", json={"username": user["username"], "password": user["password"]}
    )
    cookie = other.cookies.get("refresh_token")
    assert (
        client.post(
            "/auth/change-password",
            json={"old_password": "bad", "new_password": "NewPass-test99"},
            headers=auth(user),
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/auth/change-password",
            json={"old_password": user["password"], "new_password": "NewPass-test99"},
            headers=auth(user),
        ).status_code
        == 204
    )
    assert client.get("/users/me", headers=auth(user)).status_code == 401
    assert (
        client.get(
            "/users/me", headers=auth({"token": other.json()["access_token"]})
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/auth/refresh", headers={"Cookie": "refresh_token=" + cookie}
        ).status_code
        == 401
    )
    user["token"] = client.post(
        "/auth/login", json={"username": user["username"], "password": "NewPass-test99"}
    ).json()["access_token"]


def test_profile_and_reserved_username(client, make_user):
    import os

    a = make_user()
    updated = {"username": a["username"] + "_new", "status": "Testing"}
    assert client.patch("/users/me", json=updated, headers=auth(a)).status_code == 200
    profile = client.get("/users/me", headers=auth(a)).json()
    assert all(profile[k] == v for k, v in updated.items())
    assert (
        client.patch(
            "/users/me",
            json={"username": os.getenv("ADMIN_USERNAME", "admin")},
            headers=auth(a),
        ).status_code
        == 403
    )
