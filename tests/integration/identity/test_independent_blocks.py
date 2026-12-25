"""A block belongs to the initiator and does not manufacture contacts."""
from uuid import uuid4

from tests.support.api import auth
from tests.support.realtime import open_device as _device, until_event as _until


def test_independent_mutual_blocks_and_unblock(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    a_block, b_block = f"/users/{bob['id']}/block", f"/users/{alice['id']}/block"
    assert client.post(f"/users/{alice['id']}/block", headers=a).status_code == 400
    assert client.post(a_block, headers=a).status_code == 204
    assert client.post(a_block, headers=a).status_code == 204
    assert client.post(b_block, headers=b).status_code == 204
    for headers, target in ((a, bob), (b, alice)):
        expected = [{"user_id": target["id"], "username": target["username"]}]
        assert client.get("/users/me/blocked", headers=headers).json() == expected
        assert client.get("/contacts/blocked", headers=headers).json() == expected
        assert client.get("/contacts", headers=headers).json() == []
        assert client.get("/chats/", headers=headers).json()["chats"] == []
        assert client.get("/users/directory", params={"q": target["username"]}, headers=headers).json()["users"] == []
        assert client.post("/contacts", json={"username": target["username"]}, headers=headers).status_code == 403
        assert client.post("/chats/direct", json={"user_id": target["id"]}, headers=headers).status_code == 403
        assert client.post("/chats/direct/messages", json={
            "user_id": target["id"], "content": "blocked", "client_id": str(uuid4())
        }, headers=headers).status_code == 403
    assert client.delete(a_block, headers=a).status_code == 204
    assert client.delete(a_block, headers=a).status_code == 204
    assert client.get("/users/me/blocked", headers=a).json() == []
    assert client.get("/users/me/blocked", headers=b).json()[0]["user_id"] == alice["id"]
    assert client.get("/users/search", params={"q": bob["username"]}, headers=a).json() == []
    assert client.delete(b_block, headers=b).status_code == 204
    for headers, target in ((a, bob), (b, alice)):
        assert client.get("/contacts", headers=headers).json() == []
        assert client.get("/chats/", headers=headers).json()["chats"] == []
        assert client.get("/users/directory", params={"q": target["username"]}, headers=headers).json()["users"][0]["id"] == target["id"]
    result = client.post("/chats/direct/messages", json={
        "user_id": bob["id"], "content": "allowed", "client_id": str(uuid4())
    }, headers=a).raise_for_status().json()
    assert result["chat_id"]


def test_deleting_legacy_contact_cannot_remove_personal_block(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    client.post("/contacts", headers=a, json={"username": bob["username"]}).raise_for_status()
    chat = client.post("/chats/direct", headers=a, json={"user_id": bob["id"]}).raise_for_status().json()["id"]
    client.post(f"/users/{bob['id']}/block", headers=a).raise_for_status()
    assert client.delete(f"/contacts/{alice['id']}", headers=b).status_code == 403
    client.delete(f"/contacts/{bob['id']}", headers=a).raise_for_status()
    assert client.get("/contacts", headers=a).json() == []
    assert client.get("/users/me/blocked", headers=a).json()[0]["user_id"] == bob["id"]
    assert client.get("/chats/", headers=a).json()["chats"][0]["contact_status"] == "blocked"
    assert client.post(f"/chats/{chat}/messages", headers=b, json={"content": "blocked"}).status_code == 403
    client.delete(f"/users/{bob['id']}/block", headers=a).raise_for_status()
    assert client.get("/contacts", headers=a).json() == []
    assert client.get("/chats/", headers=a).json()["chats"][0]["contact_status"] is None


def test_standalone_block_does_not_notify_other_user(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    with _device(client, a) as actor, _device(client, b) as other:
        for device in (actor, other):
            device.send("ping:sync")
            _until(device, "pong")
        client.post(f"/users/{bob['id']}/block", headers=a).raise_for_status()
        assert _until(actor, "contact_updated")["user_id"] == bob["id"]
        # The blocked user must not receive the personal block event or
        # an offline notification about someone with no mutual relationship.
        other.send("ping:sync")
        import json
        while True:
            event = json.loads(other.recv(timeout=4))
            assert event["type"] not in ("contact_updated", "user_offline")
            if event["type"] == "pong":
                break
