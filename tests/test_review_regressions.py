"""Приёмочные тесты API на изолированном стенде с фикстурами tests/conftest.py."""

import io

import pytest
from PIL import Image


@pytest.fixture
def dialog(client, make_user):
    sender = make_user()
    recipient = make_user()
    headers = {"Authorization": f"Bearer {sender['token']}"}
    result = client.post(
        "/contacts", json={"username": recipient["username"]}, headers=headers
    )
    assert result.status_code == 201
    result = client.post(
        "/chats/direct", json={"user_id": recipient["id"]}, headers=headers
    )
    assert result.status_code == 201
    chat_url = f"/chats/{result.json()['id']}"
    try:
        yield chat_url + "/messages", headers
    finally:
        cleanup = client.delete(chat_url, headers=headers)
        assert cleanup.status_code == 204


def _send(client, dialog, **body):
    url, headers = dialog
    response = client.post(url, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client, headers):
    stream = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(stream, format="PNG")
    response = client.post(
        "/media/upload",
        headers=headers,
        files={"file": ("sample.png", stream.getvalue(), "image/png")},
    )
    assert response.status_code == 200
    return response.json()


def test_photo_without_caption(client, dialog):
    url, headers = dialog
    media = _upload(client, headers)
    sent = _send(client, dialog, media_id=media["id"])
    assert sent["media_url"] == media["url"]
    response = client.get(url, headers=headers)
    assert response.status_code == 200
    stored = next(m for m in response.json()["messages"] if m["id"] == sent["id"])
    assert stored["media_url"] == media["url"]
    assert stored["content"] == ""


def test_deleted_original_hidden_in_old_reply(client, dialog):
    url, headers = dialog
    media = _upload(client, headers)
    original = _send(client, dialog, content="Оригинал", media_id=media["id"])
    reply = _send(client, dialog, content="Ответ", reply_to_id=original["id"])
    assert reply["reply_to"]["media_url"] == media["url"]
    deleted = client.delete(f"{url}/{original['id']}", headers=headers)
    assert deleted.status_code == 204
    history = client.get(url, headers=headers)
    assert history.status_code == 200
    messages = history.json()["messages"]
    assert all(m["id"] != original["id"] for m in messages)
    stored = next(m for m in messages if m["id"] == reply["id"])
    preview = stored.get("reply_to") or {}
    assert preview.get("content") != "Оригинал"
    assert not preview.get("media_url")


def test_cannot_create_reply_to_deleted_original(client, dialog):
    url, headers = dialog
    original = _send(client, dialog, content="Удалено")
    deleted = client.delete(f"{url}/{original['id']}", headers=headers)
    assert deleted.status_code == 204
    response = client.post(
        url, json={"content": "Ответ", "reply_to_id": original["id"]}, headers=headers
    )
    assert response.status_code in {404, 410}


def test_whitespace_edit_preserves_text(client, dialog):
    url, headers = dialog
    original = _send(client, dialog, content="Исходный текст")
    response = client.put(
        f"{url}/{original['id']}", json={"new_content": "   "}, headers=headers
    )
    assert response.status_code in {400, 422}
    history = client.get(url, headers=headers)
    assert history.status_code == 200
    msg = next(m for m in history.json()["messages"] if m["id"] == original["id"])
    assert msg["content"] == "Исходный текст"


def test_reaction_exceeds_database_limit(client, dialog):
    url, headers = dialog
    original = _send(client, dialog, content="Реакция")
    response = client.post(
        f"{url}/{original['id']}/reactions", json={"emoji": "x" * 33}, headers=headers
    )
    assert response.status_code in {400, 422}


def auth(user):
    return {"Authorization": "Bearer " + user["token"]}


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


def test_parallel_direct_chat(client, make_user):
    from concurrent.futures import ThreadPoolExecutor

    a, b = make_user(), make_user()

    def create(i):
        sender, receiver = (a, b) if i % 2 else (b, a)
        resp = client.post(
            "/chats/direct", json={"user_id": receiver["id"]}, headers=auth(sender)
        )
        assert resp.status_code == 201
        return resp.json()["id"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = set(pool.map(create, range(16)))
    assert len(ids) == 1
    assert client.delete("/chats/" + str(ids.pop()), headers=auth(a)).status_code == 204


def test_private_media_and_avatars(client, make_user):
    a, b, c = make_user(), make_user(), make_user()
    gid = client.post(
        "/chats/group",
        json={"name": "photos", "member_ids": [b["id"]]},
        headers=auth(a),
    ).json()["id"]
    base = f"/chats/{gid}"
    media = _upload(client, auth(a))
    assert client.get(media["url"]).status_code in (401, 403)
    assert client.get(media["url"], headers=auth(b)).status_code == 404
    assert (
        client.post(
            base + "/messages", json={"media_id": media["id"]}, headers=auth(b)
        ).status_code
        == 404
    )
    m = _send(client, (base + "/messages", auth(a)), media_id=media["id"])
    photo = client.get(media["url"], headers=auth(b))
    assert photo.status_code == 200 and "no-store" in photo.headers["cache-control"]
    assert client.get(media["url"], headers=auth(c)).status_code == 404
    assert client.get(base + "/media", headers=auth(c)).status_code == 403
    assert (
        client.get(base + "/media", headers=auth(b)).json()["media"][0]["url"]
        == media["url"]
    )
    files = {"file": ("a.jpg", photo.content, "image/jpeg")}
    assert (
        client.post(base + "/avatar", files=files, headers=auth(b)).status_code == 403
    )
    avatar = client.post(base + "/avatar", files=files, headers=auth(a)).json()
    assert client.get(avatar["url"], headers=auth(b)).status_code == 200
    assert client.get(avatar["url"], headers=auth(c)).status_code == 404
    assert client.get(base + "/avatar/history", headers=auth(c)).status_code == 403
    profile = client.post("/users/me/avatar", files=files, headers=auth(a)).json()
    assert (
        client.get("/users/me", headers=auth(a)).json()["avatar_url"] == profile["url"]
    )
    assert client.get(profile["url"], headers=auth(b)).status_code == 200
    assert (
        client.delete(base + "/members/" + str(b["id"]), headers=auth(a)).status_code
        == 204
    )
    assert client.get(media["url"], headers=auth(b)).status_code == 404
    assert (
        client.delete(base + "/messages/" + str(m["id"]), headers=auth(a)).status_code
        == 204
    )
    assert client.get(media["url"], headers=auth(a)).status_code == 404
    assert client.delete(base, headers=auth(a)).status_code == 204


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
            json={"old_password": "bad", "new_password": "NewPass99"},
            headers=auth(user),
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/auth/change-password",
            json={"old_password": user["password"], "new_password": "NewPass99"},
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
        "/auth/login", json={"username": user["username"], "password": "NewPass99"}
    ).json()["access_token"]


def test_ws_two_processes(client, make_user):
    import json
    import os

    from websockets.sync.client import connect

    second = os.getenv("SECOND_BASE_URL")
    if not second:
        pytest.skip("Set SECOND_BASE_URL to another worker using the same DB and Redis")
    a, b = make_user(), make_user()
    gid = client.post(
        "/chats/group", json={"name": "ws", "member_ids": [b["id"]]}, headers=auth(a)
    ).json()["id"]
    base = f"/chats/{gid}"

    def socket(url):
        ticket = client.post("/auth/ws/ticket", headers=auth(b)).json()["ticket"]
        return connect(
            str(url).rstrip("/").replace("http", "ws", 1) + "/ws?ticket=" + ticket
        )

    with socket(client.base_url) as one, socket(second) as two:
        sent = _send(client, (base + "/messages", auth(a)), content="one payload")
        for device in (one, two):
            event = json.loads(device.recv(timeout=4))
            assert event["type"] == "new_message" and event["id"] == sent["id"]
        one.close()
        sent = _send(client, (base + "/messages", auth(a)), content="another")
        assert json.loads(two.recv(timeout=4))["id"] == sent["id"]
    assert client.delete(base, headers=auth(a)).status_code == 204


def test_wrong_chat_and_unblock(client, make_user):
    a, b = make_user(), make_user()
    assert (
        client.post(
            "/contacts", json={"username": b["username"]}, headers=auth(a)
        ).status_code
        == 201
    )
    gid = client.post(
        "/chats/direct", json={"user_id": b["id"]}, headers=auth(a)
    ).json()["id"]
    base = f"/chats/{gid}"
    m = _send(client, (base + "/messages", auth(a)), content="original")
    wrong = f"/chats/{gid + 10000}/messages/{m['id']}"
    assert (
        client.put(wrong, json={"new_content": "edited"}, headers=auth(a)).status_code
        == 404
    )
    assert client.delete(wrong, headers=auth(a)).status_code == 404
    assert (
        client.post(
            wrong + "/reactions", json={"emoji": "yes"}, headers=auth(a)
        ).status_code
        == 404
    )
    contact = "/contacts/" + str(b["id"])
    assert client.post(contact + "/block", headers=auth(a)).status_code == 204
    assert (
        client.delete("/contacts/" + str(a["id"]), headers=auth(b)).status_code == 403
    )
    assert (
        client.post(
            base + "/messages", json={"content": "hi"}, headers=auth(b)
        ).status_code
        == 403
    )
    assert client.post(contact + "/unblock", headers=auth(a)).status_code == 204
    assert (
        client.post(
            base + "/messages", json={"content": "hi"}, headers=auth(b)
        ).status_code
        == 201
    )
    assert client.delete(base, headers=auth(a)).status_code == 204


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
