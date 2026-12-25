"""Public/private directory and reuse of the existing group membership ACL."""

import uuid
from concurrent.futures import ThreadPoolExecutor

from tests.test_media import make_jpeg_bytes
from tests.test_review_regressions import auth


def create(client, headers, slug, visibility="public"):
    return client.post("/channels/", headers=headers, json={
        "name": "Team channel", "slug": slug, "visibility": visibility,
        "description": "A channel for the team",
    }).raise_for_status().json()


def test_channel_visibility_membership_permissions_and_ownership(client, make_user):
    owner, peer, stranger = make_user(), make_user(), make_user()
    a, b, c = auth(owner), auth(peer), auth(stranger)
    slug = "team-" + uuid.uuid4().hex[:12]
    public = create(client, a, slug)
    private = create(client, a, slug + "-secret", "private")
    p, s = public["id"], private["id"]
    private_owner = a
    collision_public = None
    try:
        assert public["role"] == private["role"] == "admin"
        visible = {item["id"]: item for item in client.get("/channels/", headers=b).raise_for_status().json()["channels"]}
        assert p in visible and visible[p]["role"] is None and s not in visible
        assert client.get(f"/channels/{s}", headers=b).status_code == 404
        assert client.post(f"/channels/{s}/join", headers=b).status_code == 404
        for suffix in ("/messages", "/members", "/media"):
            assert client.get(f"/chats/{s}{suffix}", headers=b).status_code == 403
        assert client.get(f"/chats/{p}/messages", headers=b).status_code == 403
        assert client.get(f"/channels/{p}", headers=b).raise_for_status().json()["role"] is None

        # A private name cannot block public creation, which would expose it.
        collision_public = create(client, c, private["slug"])
        chat_ids = {item["id"] for item in client.get("/chats/", headers=c).raise_for_status().json()["chats"]}
        duplicate = client.post("/channels/", headers=c, json={"name": "Duplicate", "slug": slug})
        assert duplicate.status_code == 409
        assert {item["id"] for item in client.get("/chats/", headers=c).json()["chats"]} == chat_ids

        message = client.post(f"/chats/{p}/messages", headers=a, json={"content": "public history"}).raise_for_status().json()
        with ThreadPoolExecutor(max_workers=4) as pool:
            joined = list(pool.map(lambda _: client.post(f"/channels/{p}/join", headers=b), range(4)))
        assert all(response.status_code == 200 and response.json()["role"] == "member" for response in joined)
        members = client.get(f"/chats/{p}/members", headers=b).raise_for_status().json()["members"]
        assert sum(member["id"] == peer["id"] for member in members) == 1
        chat = next(item for item in client.get("/chats/", headers=b).json()["chats"] if item["id"] == p)
        assert chat["type"] == "group" and chat["channel"]["slug"] == slug
        assert client.get(f"/chats/{p}/messages?mark_read=false", headers=b).json()["messages"][0]["id"] == message["id"]
        assert client.delete(f"/channels/{p}/membership", headers=b).status_code == 204
        assert client.get(f"/chats/{p}/messages", headers=b).status_code == 403
        assert client.get(f"/channels/{p}", headers=b).json()["role"] is None

        image = client.post("/media/upload", headers=a, files={"file": ("private.jpg", make_jpeg_bytes(), "image/jpeg")}).raise_for_status().json()
        client.post(f"/chats/{s}/messages", headers=a, json={"content": "private history", "media_id": image["id"]}).raise_for_status()
        assert client.get(image["url"], headers=b).status_code == 404
        client.post(f"/chats/{s}/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
        assert client.get(f"/channels/{s}", headers=b).json()["role"] == "member"
        assert client.get(image["url"], headers=b).status_code == 200
        assert client.post(f"/chats/{s}/members", headers=b, json={"user_id": stranger["id"]}).status_code == 403
        assert client.patch(f"/channels/{s}/ownership", headers=b, json={"user_id": stranger["id"]}).status_code == 403
        assert client.delete(f"/channels/{s}/membership", headers=a).status_code == 409
        assert client.delete("/users/me", headers=a).status_code == 409
        assert client.get("/users/me", headers=a).status_code == 200
        assert client.patch(f"/channels/{s}/ownership", headers=a, json={"user_id": stranger["id"]}).status_code == 404
        transfer = client.patch(f"/channels/{s}/ownership", headers=a, json={"user_id": peer["id"]}).raise_for_status().json()
        private_owner = b
        assert transfer["role"] == "member"
        assert client.get(f"/channels/{s}", headers=b).json()["role"] == "admin"
        assert client.delete(f"/channels/{s}/membership", headers=a).status_code == 204
        assert client.get(f"/channels/{s}", headers=a).status_code == 404
        assert client.get(f"/chats/{s}/messages", headers=a).status_code == 403
        assert client.get(image["url"], headers=a).status_code == 404
        assert client.get(image["url"], headers=c).status_code == 404
    finally:
        client.delete(f"/chats/{s}", headers=private_owner).raise_for_status()
        client.delete(f"/chats/{p}", headers=a).raise_for_status()
        if collision_public:
            client.delete(f"/chats/{collision_public['id']}", headers=c).raise_for_status()


def test_channel_list_cursor_and_legacy_group_shape(client, make_user):
    owner = make_user()
    headers = auth(owner)
    slug = "page-" + uuid.uuid4().hex[:10]
    ids = []
    group_id = None
    try:
        for i in range(3):
            ids.append(create(client, headers, f"{slug}-{i}", "private")["id"])
        first = client.get("/channels/", headers=headers, params={"limit": 2}).raise_for_status().json()
        assert [x["id"] for x in first["channels"]] == ids[1:][::-1]
        second = client.get("/channels/", headers=headers, params={"limit": 2, "cursor": first["next_cursor"]}).raise_for_status().json()
        assert second["channels"][0]["id"] == ids[0]
        assert client.get("/channels/?limit=101", headers=headers).status_code == 422
        assert client.post("/channels/", headers=headers, json={"name": "Bad", "slug": "INVALID/SLUG"}).status_code == 422
        group_id = client.post("/chats/group", headers=headers, json={"name": "Legacy group", "member_ids": []}).raise_for_status().json()["id"]
        legacy = next(c for c in client.get("/chats/", headers=headers).json()["chats"] if c["id"] == group_id)
        assert legacy["type"] == "group" and "channel" not in legacy
    finally:
        for chat_id in ids + ([group_id] if group_id else []):
            client.delete(f"/chats/{chat_id}", headers=headers).raise_for_status()


def test_channel_websocket_visibility_after_join_and_leave(client, make_user):
    import json
    import time

    from websockets.sync.client import connect

    owner, peer = make_user(), make_user()
    a, b = auth(owner), auth(peer)
    channel = create(client, a, "ws-" + uuid.uuid4().hex[:12], "private")
    cid = channel["id"]
    ticket = client.post("/auth/ws/ticket", headers=b).raise_for_status().json()["ticket"]
    wsurl = str(client.base_url).rstrip("/").replace("http", "ws", 1) + "/ws?ticket=" + ticket

    def until(ws, event_type):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            event = json.loads(ws.recv(timeout=max(0.01, deadline - time.monotonic())))
            if event["type"] == event_type:
                return event
        raise AssertionError(f"No event {event_type}")

    def no_message(ws):
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            try:
                event = json.loads(ws.recv(timeout=max(0.01, deadline - time.monotonic())))
            except TimeoutError:
                return
            assert not (event["type"] == "new_message" and event["chat_id"] == cid)

    try:
        with connect(wsurl, open_timeout=5) as ws:
            ws.send("ping:sync")
            until(ws, "pong")
            client.post(f"/chats/{cid}/messages", headers=a, json={"content": "invisible"}).raise_for_status()
            no_message(ws)
            client.post(f"/chats/{cid}/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
            assert until(ws, "group_member_added")["chat_id"] == cid
            message = client.post(f"/chats/{cid}/messages", headers=a, json={"content": "visible"}).raise_for_status().json()
            assert until(ws, "new_message")["id"] == message["id"]
            client.delete(f"/channels/{cid}/membership", headers=b).raise_for_status()
            assert until(ws, "member_removed")["chat_id"] == cid
            client.post(f"/chats/{cid}/messages", headers=a, json={"content": "invisible again"}).raise_for_status()
            no_message(ws)
    finally:
        client.delete(f"/chats/{cid}", headers=a).raise_for_status()
