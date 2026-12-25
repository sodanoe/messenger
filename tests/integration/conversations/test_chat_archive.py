"""Archived conversations preserve reads and ACL and serialize against writes."""
from concurrent.futures import ThreadPoolExecutor
import os
from uuid import uuid4

import httpx
import pytest

from tests.support.api import auth
from tests.support.media import make_jpeg_bytes


@pytest.mark.parametrize("channel", [False, True])
def test_archive_blocks_content_changes_and_preserves_history(client, make_user, channel):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(owner["token"]), auth(peer["token"]), auth(outsider["token"])
    if channel:
        cid = client.post("/channels/", headers=a, json={
            "name": "Archive channel QA", "slug": "archive-" + uuid4().hex[:8],
            "visibility": "public",
        }).raise_for_status().json()["id"]
        client.post(f"/channels/{cid}/join", headers=b).raise_for_status()
    else:
        cid = client.post("/chats/group", headers=a, json={
            "name": "Archive group QA", "member_ids": [peer["id"]],
        }).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    req = {"content": "Archive retained history", "client_id": str(uuid4())}
    try:
        msg = client.post(path + "/messages", headers=b, json=req).raise_for_status().json()
        mid = msg["id"]
        thread = client.post(path + "/messages", headers=b, json={"content": "Thread history", "thread_root_id": mid}).raise_for_status().json()
        message = f"{path}/messages/{mid}"
        client.post(message + "/reactions", headers=b, json={"emoji": "👍"}).raise_for_status()
        avatar = client.post(path + "/avatar", headers=a, files={"file": ("avatar.jpg", make_jpeg_bytes(), "image/jpeg")}).raise_for_status().json()
        assert client.patch(path + "/archive", headers=b, json={"archived": True}).status_code == 403
        assert client.patch(path + "/archive", headers=c, json={"archived": True}).status_code == 404
        assert client.patch(path + "/archive", headers=a, json={"archived": "yes"}).status_code == 422
        for _ in range(2):
            assert client.patch(path + "/archive", headers=a, json={"archived": True}).status_code == 204
        for headers in (a, b):
            assert next(ch for ch in client.get("/chats/", headers=headers).json()["chats"] if ch["id"] == cid)["archived"]
            assert client.get(path + "/messages", headers=headers).raise_for_status().json()["messages"]
            assert client.get(f"{path}/threads/{mid}/messages", headers=headers).raise_for_status().json()["messages"][0]["id"] == thread["id"]
        assert client.post(path + "/read", headers=a, json={"message_id": thread["id"]}).is_success
        assert client.post(path + "/messages", headers=b, json=req).raise_for_status().json()["id"] == mid
        assert client.post(path + "/messages", headers=b, json={"content": "Blocked new"}).status_code == 409
        assert client.post(path + "/messages", headers=b, json={"content": "Blocked reply", "thread_root_id": mid}).status_code == 409
        assert client.put(message, headers=b, json={"new_content": "Changed"}).status_code == 409
        assert client.delete(message, headers=b).status_code == 409
        assert client.post(message + "/reactions", headers=b, json={"emoji": "❤️"}).status_code == 409
        assert client.delete(message + "/reactions/👍", headers=b).status_code == 409
        assert client.post(path + "/avatar", headers=a, files={"file": ("new.jpg", make_jpeg_bytes(), "image/jpeg")}).status_code == 409
        assert client.delete(path + f"/avatar/{avatar['id']}", headers=a).status_code == 409
        assert client.get(path + "/avatar", headers=b).json()["id"] == avatar["id"]
        assert client.post(path + "/members", headers=a, json={"user_id": outsider["id"]}).status_code == 409
        assert client.delete(path, headers=a).status_code == 409
        if channel:
            assert client.get(f"/channels/{cid}", headers=c).json()["archived"]
            assert client.post(f"/channels/{cid}/join", headers=c).status_code == 409
            assert client.patch(f"/channels/{cid}", headers=a, json={"description": "changed"}).status_code == 409
        else:
            assert client.patch(path + "/name", headers=a, json={"name": "Changed"}).status_code == 409
        assert client.get(path + "/messages", headers=c).status_code == 403
        # Security administration remains possible while archived.
        assert client.delete(path + f"/members/{peer['id']}", headers=a).status_code == 204
        assert client.get(path + "/messages", headers=b).status_code == 403
        assert client.patch(path + "/archive", headers=a, json={"archived": False}).status_code == 204
        client.post(path + "/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
        assert client.post(path + "/messages", headers=b, json={"content": "Restored"}).is_success
        history = client.get(path + "/messages", headers=b).raise_for_status().json()["messages"]
        assert any(m["id"] == mid and m["content"] == req["content"] for m in history)
    finally:
        client.patch(path + "/archive", headers=a, json={"archived": False}).raise_for_status()
        client.delete(path, headers=a).raise_for_status()


def test_private_archive_discovery_and_send_race(client, make_user):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(owner["token"]), auth(peer["token"]), auth(outsider["token"])
    slug = "hidden-archive-" + uuid4().hex[:8]
    cid = client.post("/channels/", headers=a, json={
        "name": "Hidden archive", "slug": slug, "visibility": "private",
    }).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    client.post(path + "/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
    base = str(client.base_url).rstrip("/")
    second = os.environ.get("SECOND_BASE_URL", base).rstrip("/")
    def archive():
        return httpx.patch(base + path + "/archive", headers=a, json={"archived": True}, timeout=15).status_code
    def send():
        return httpx.post(second + path + "/messages", headers=b, json={"content": "Raced"}, timeout=15).status_code
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            archive_result, send_result = pool.submit(archive), pool.submit(send)
            assert archive_result.result() == 204
            code = send_result.result()
            assert code in (201, 409)
        assert client.get(f"/channels/{cid}", headers=c).status_code == 404
        assert client.get("/channels/", headers=c, params={"q": slug}).json()["channels"] == []
        assert client.post(f"/channels/{cid}/join", headers=c).status_code == 404
        assert client.post(path + "/messages", headers=b, json={"content": "Too late"}).status_code == 409
        history = client.get(path + "/messages", headers=b).json()["messages"]
        assert len(history) == (1 if code == 201 else 0)
        # Ownership may be transferred while archived, only the new owner restores.
        client.patch(f"/channels/{cid}/ownership", headers=a, json={"user_id": peer["id"]}).raise_for_status()
        assert client.patch(path + "/archive", headers=a, json={"archived": False}).status_code == 403
        assert client.patch(path + "/archive", headers=b, json={"archived": False}).status_code == 204
    finally:
        for headers in (b, a):
            client.patch(path + "/archive", headers=headers, json={"archived": False})
            if client.delete(path, headers=headers).status_code == 204:
                break
    direct = client.post("/chats/direct", headers=a, json={"user_id": outsider["id"]}).raise_for_status().json()["id"]
    try:
        assert client.patch(f"/chats/{direct}/archive", headers=a, json={"archived": True}).status_code == 400
    finally:
        client.delete(f"/chats/{direct}", headers=a).raise_for_status()
