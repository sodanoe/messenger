"""Presence and direct read receipts survive chat-list refreshes."""



from tests.support.api import get_chat as _chat
from tests.support.api import auth
from tests.support.realtime import open_device as _device, until_event as _until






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
