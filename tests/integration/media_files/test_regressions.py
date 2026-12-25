"""Targeted acceptance regressions."""
import pytest
from tests.support.api import auth, send_message as _send
from tests.support.media import upload_image as _upload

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
