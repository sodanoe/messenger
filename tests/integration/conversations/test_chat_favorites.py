"""Favorites are personal, including their cross-device notifications."""
import json
import time
from uuid import uuid4

from websockets.sync.client import connect

from tests.support.api import auth


def chat(client, headers, cid):
    return next(row for row in client.get("/chats/", headers=headers).raise_for_status().json()["chats"] if row["id"] == cid)


def test_favorites_personal_and_preserve_archive_visibility(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(alice["token"]), auth(bob["token"]), auth(outsider["token"])
    group = client.post("/chats/group", headers=a, json={"name": "Favorite group", "member_ids": [bob["id"]]}).raise_for_status().json()["id"]
    channel = client.post("/channels/", headers=a, json={
        "name": "Favorite private", "slug": "fav-" + uuid4().hex[:8], "visibility": "private",
    }).raise_for_status().json()["id"]
    client.post("/contacts", headers=a, json={"username": bob["username"]}).raise_for_status()
    direct = client.post("/chats/direct", headers=a, json={"user_id": bob["id"]}).raise_for_status().json()["id"]
    try:
        for cid in (direct, group, channel):
            path = f"/chats/{cid}/favorite"
            assert chat(client, a, cid)["favorite"] is False
            assert client.patch(path, headers=c, json={"favorite": True}).status_code == 404
            assert client.patch(path, headers=a, json={"favorite": 1}).status_code == 422
            for _ in range(2):
                assert client.patch(path, headers=a, json={"favorite": True}).status_code == 204
            assert chat(client, a, cid)["favorite"] is True
            if cid != channel:
                assert chat(client, b, cid)["favorite"] is False
                client.patch(path, headers=b, json={"favorite": True}).raise_for_status()
                client.patch(path, headers=a, json={"favorite": False}).raise_for_status()
                assert chat(client, b, cid)["favorite"] is True
                client.patch(path, headers=a, json={"favorite": True}).raise_for_status()
        client.patch(f"/chats/{direct}/visibility", headers=a, json={"hidden": True}).raise_for_status()
        assert chat(client, a, direct)["hidden"] and chat(client, a, direct)["favorite"]
        client.post(f"/chats/{direct}/messages", headers=b, json={"content": "Reopen favorite"}).raise_for_status()
        assert not chat(client, a, direct)["hidden"] and chat(client, a, direct)["favorite"]
        client.patch(f"/chats/{group}/archive", headers=a, json={"archived": True}).raise_for_status()
        assert chat(client, a, group)["archived"] and chat(client, a, group)["favorite"]
        client.patch(f"/chats/{group}/archive", headers=a, json={"archived": False}).raise_for_status()
        assert chat(client, a, group)["favorite"]
    finally:
        client.patch(f"/chats/{group}/archive", headers=a, json={"archived": False})
        for cid in (direct, group, channel):
            client.delete(f"/chats/{cid}", headers=a).raise_for_status()


def test_favorite_websocket_only_actor(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    cid = client.post("/chats/group", headers=a, json={"name": "Private preference", "member_ids": [bob["id"]]}).raise_for_status().json()["id"]
    base = str(client.base_url).rstrip("/").replace("http", "ws", 1)
    def socket(headers):
        ticket = client.post("/auth/ws/ticket", headers=headers).raise_for_status().json()["ticket"]
        return connect(base + "/ws?ticket=" + ticket)
    def receive_update(ws, duration):
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            try:
                event = json.loads(ws.recv(timeout=max(0.01, deadline - time.monotonic())))
            except TimeoutError:
                return False
            if event.get("type") == "chat_updated" and event.get("chat_id") == cid:
                return True
        return False

    try:
        with socket(a) as actor, socket(b) as peer:
            for ws in (actor, peer):
                ws.send("ping:sync")
                for _ in range(20):
                    if json.loads(ws.recv(timeout=5))["type"] == "pong":
                        break
                else:
                    raise AssertionError("WebSocket did not synchronize")
            client.patch(f"/chats/{cid}/favorite", headers=a, json={"favorite": True}).raise_for_status()
            assert receive_update(actor, 5)
            assert not receive_update(peer, .7)
            assert chat(client, b, cid)["favorite"] is False
    finally:
        client.delete(f"/chats/{cid}", headers=a).raise_for_status()
