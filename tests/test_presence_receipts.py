"""Presence and direct read receipts survive chat-list refreshes."""

import json

from websockets.sync.client import connect

from app.schemas.ws import server_event_adapter
from tests.test_delivery_v2 import _chat
from tests.test_review_regressions import auth


def _device(client, headers):
    ticket = client.post("/auth/ws/ticket", headers=headers).json()["ticket"]
    return connect(
        str(client.base_url).rstrip("/").replace("http", "ws", 1)
        + "/ws?ticket="
        + ticket
    )


def _until(device, expected):
    for _ in range(12):
        event = json.loads(device.recv(timeout=4))
        server_event_adapter.validate_python(event)
        if event["type"] == expected:
            return event
    raise AssertionError(expected)


def test_connected_before_contact_and_read_ack(client, make_user):
    sender, reader = make_user(), make_user()
    a, b = auth(sender), auth(reader)
    with _device(client, a) as one, _device(client, b) as two:
        for device in [one, two]:
            device.send("ping:sync")
            _until(device, "pong")
        client.post(
            "/contacts", headers=a, json={"username": reader["username"]}
        ).raise_for_status()
        assert _until(one, "user_online")["user_id"] == reader["id"]
        assert _until(two, "user_online")["user_id"] == sender["id"]
        cid = client.post(
            "/chats/direct", headers=a, json={"user_id": reader["id"]}
        ).json()["id"]
        assert _chat(client, a, cid)["is_online"]
        base = f"/chats/{cid}"
        mid = client.post(
            base + "/messages", headers=a, json={"content": "receipt"}
        ).json()["id"]
        sent = _until(two, "new_message")
        assert sent["id"] == mid and "change_version" in sent and "reply_to" in sent
        client.get(base + "/messages?mark_read=false", headers=b).raise_for_status()
        assert not _chat(client, a, cid)["peer_read_through"]
        client.post(
            base + "/read", headers=b, json={"message_id": mid}
        ).raise_for_status()
        event = _until(one, "messages_read")
        assert event["chat_id"] == cid and event["message_id"] == mid
        assert _chat(client, a, cid)["peer_read_through"] == mid
        two.close()
        assert _until(one, "user_offline")["user_id"] == reader["id"]
        assert not _chat(client, a, cid)["is_online"]
        client.delete(base, headers=a).raise_for_status()
