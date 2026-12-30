"""Album delivery/ACL on disposable integration stack."""
from uuid import uuid4

from tests.support.api import auth
from tests.support.media import make_jpeg_bytes
from tests.support.realtime import open_device, until_event


def upload(client, headers, number):
    return client.post("/media/upload", headers=headers, files={
        "file": (f"photo{number}.jpg", make_jpeg_bytes(10 + number, 10), "image/jpeg"),
    }).raise_for_status().json()


def attachment_ids(message):
    return [item["id"] for item in message["attachments"]]


def test_album_order_replay_gallery_thread_and_delete(client, make_user):
    owner, peer, outsider = [make_user() for _ in range(3)]
    a, b, x = map(auth, (owner, peer, outsider))
    cid = client.post("/chats/group", headers=a, json={
        "name": "Album", "member_ids": [peer["id"]],
    }).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    try:
        photos = [upload(client, a, i) for i in range(1, 4)]
        foreign = upload(client, x, 4)
        file = client.post("/media/files", headers=a, files={
            "file": ("sample.txt", b"sample", "text/plain"),
        }).raise_for_status().json()
        ordered = [photo["id"] for photo in reversed(photos)]
        body = {"media_ids": ordered, "client_id": str(uuid4())}
        assert client.post(path + "/messages", headers=a, json={"media_ids": [ordered[0], foreign["id"]]}).status_code == 404
        assert client.post(path + "/messages", headers=a, json={"media_ids": [ordered[0], file["id"]]}).status_code == 422
        assert client.post(path + "/messages", headers=a, json={"media_ids": [ordered[0], ordered[0]]}).status_code == 422
        for photo in photos:
            assert client.get(photo["url"], headers=b).status_code == 404
        with open_device(client, b) as device:
            message = client.post(path + "/messages", headers=a, json=body).raise_for_status().json()
            assert attachment_ids(message) == ordered
            assert message["media_url"] == photos[-1]["url"]
            event = until_event(device, "new_message")
            assert attachment_ids(event) == ordered
        mid = message["id"]
        retry = client.post(path + "/messages", headers=a, json=body).raise_for_status().json()
        assert retry["id"] == mid and retry["deduplicated"] is True
        assert attachment_ids(retry) == ordered
        assert client.post(path + "/messages", headers=a, json={**body, "media_ids": list(reversed(ordered))}).status_code == 409
        thread = client.post(path + "/messages", headers=a, json={
            "media_ids": ordered[:2], "thread_root_id": mid,
        }).raise_for_status().json()
        history = client.get(path + "/messages", headers=b).raise_for_status().json()["messages"]
        assert attachment_ids(next(item for item in history if item["id"] == mid)) == ordered
        assert attachment_ids(client.get(path + f"/threads/{mid}/messages", headers=b).raise_for_status().json()["messages"][0]) == ordered[:2]
        gallery = client.get(path + "/media", headers=b, params={"limit": 1}).raise_for_status().json()
        assert [item["attachment_id"] for item in gallery["media"]] == ordered[:2]
        assert gallery["next_cursor"] == thread["id"]
        gallery2 = client.get(path + "/media", headers=b, params={"cursor": gallery["next_cursor"], "limit": 1}).raise_for_status().json()
        assert [item["attachment_id"] for item in gallery2["media"]] == ordered
        for photo in photos:
            assert client.get(photo["url"], headers=b).status_code == 200
            assert client.get(photo["url"], headers=x).status_code == 404
        client.delete(path + f"/messages/{mid}", headers=a).raise_for_status()
        assert client.get(photos[0]["url"], headers=b).status_code == 404
        for photo in photos[1:]:
            assert client.get(photo["url"], headers=b).status_code == 200
        client.delete(path + f"/messages/{thread['id']}", headers=a).raise_for_status()
        for photo in photos:
            assert client.get(photo["url"], headers=a).status_code == 404
            assert client.get(photo["url"], headers=b).status_code == 404
    finally:
        client.delete(path, headers=a).raise_for_status()


def test_first_direct_album(client, make_user):
    owner, peer = make_user(), make_user()
    a, b = auth(owner), auth(peer)
    photos = [upload(client, a, i) for i in range(1, 3)]
    ids = [photo["id"] for photo in photos]
    body = {"user_id": peer["id"], "media_ids": ids, "client_id": str(uuid4())}
    result = client.post("/chats/direct/messages", headers=a, json=body).raise_for_status().json()
    assert attachment_ids(result) == ids
    path = f"/chats/{result['chat_id']}"
    history = client.get(path + "/messages", headers=b).raise_for_status().json()["messages"]
    assert attachment_ids(history[0]) == ids
    retry = client.post("/chats/direct/messages", headers=a, json=body).raise_for_status().json()
    assert retry["id"] == result["id"] and retry["deduplicated"]
    client.delete(path + f"/messages/{result['id']}", headers=a).raise_for_status()
    for photo in photos:
        assert client.get(photo["url"], headers=b).status_code == 404
