"""Logical uploads remain independently authorized even when content is equal."""
from concurrent.futures import ThreadPoolExecutor
import os

import httpx

from tests.support.api import BASE_URL, auth
from tests.support.media import make_jpeg_bytes


def upload_file(client, headers, name, data):
    return client.post("/media/files", headers=headers,
                       files={"file": (name, data, "text/plain")}).raise_for_status().json()


def test_logical_attachments_remain_independent(client, make_user):
    sender, left, right = make_user(), make_user(), make_user()
    a, b, c = map(auth, (sender, left, right))
    chats = [
        client.post("/chats/group", headers=a, json={"name":"Dedup ACL", "member_ids":[user["id"]]}).raise_for_status().json()["id"]
        for user in (left, right)
    ]
    try:
        data = b"same private upload"
        first = upload_file(client, a, "first.txt", data)
        second = upload_file(client, a, "second.txt", data)
        foreign = upload_file(client, b, "foreign.txt", data)
        assert len({m["id"] for m in (first, second, foreign)}) == 3
        assert len({m["url"] for m in (first, second, foreign)}) == 3
        assert all("/blobs/" not in m["url"] for m in (first, second, foreign))
        for media in (first, second):
            assert client.get(media["url"], headers=b).status_code == 404
        assert client.get(foreign["url"], headers=a).status_code == 404
        messages = [
            client.post(f"/chats/{cid}/messages", headers=a,
                        json={"media_id":media["id"]}).raise_for_status().json()
            for cid, media in zip(chats, (first, second), strict=True)
        ]
        for media, allowed, denied, name in ((first,b,c,"first.txt"), (second,c,b,"second.txt")):
            resp = client.get(media["url"], headers=allowed).raise_for_status()
            assert resp.content == data and name in resp.headers["content-disposition"]
            assert client.get(media["url"], headers=denied).status_code == 404
        client.delete(f"/chats/{chats[0]}/messages/{messages[0]['id']}", headers=a).raise_for_status()
        assert client.get(first["url"], headers=b).status_code == 404
        assert client.get(second["url"], headers=c).raise_for_status().content == data
        client.delete(f"/chats/{chats[1]}", headers=a).raise_for_status()
        chats.pop()
        assert client.get(second["url"], headers=c).status_code == 404
        assert client.get(foreign["url"], headers=b).raise_for_status().content == data
    finally:
        for cid in chats:
            client.delete(f"/chats/{cid}", headers=a).raise_for_status()


def test_concurrent_same_image_across_workers(client, make_user, admin_token):
    user = make_user()
    headers = auth(user)
    image = make_jpeg_bytes()

    def upload(base):
        with httpx.Client(base_url=base, timeout=20) as worker:
            return worker.post("/media/upload", headers=headers,
                               files={"file": ("same.jpg", image, "image/jpeg")}).raise_for_status().json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(upload, (BASE_URL, os.getenv("SECOND_BASE_URL") or BASE_URL)))
    assert first["id"] != second["id"]
    assert first["url"] != second["url"]
    assert first["size"] == second["size"] > 0
    assert client.get(first["url"], headers=headers).raise_for_status().content == client.get(second["url"], headers=headers).raise_for_status().content
    assert client.get(first["url"].replace("/media/", "/media/blobs/"), headers=headers).status_code == 404

    # A changed image transform profile is not interchangeable.
    admin = auth(admin_token)
    policy = client.get("/admin/media-settings", headers=admin).raise_for_status().json()
    new_quality = 80 if policy["quality"] != 80 else 45
    try:
        client.patch("/admin/media-settings", headers=admin,
                     json={"quality":new_quality, "max_size":policy["max_size"]}).raise_for_status()
        third = upload(BASE_URL)
        assert third["id"] not in (first["id"], second["id"])
        assert client.get(third["url"], headers=headers).status_code == 200
    finally:
        client.patch("/admin/media-settings", headers=admin,
                     json={"quality":policy["quality"], "max_size":policy["max_size"]}).raise_for_status()
