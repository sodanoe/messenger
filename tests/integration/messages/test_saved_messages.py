"""Private saved messages respect membership, deletion, idempotency and paging."""
import json
import time

from tests.support.api import auth
from tests.support.realtime import open_device, until_event


def test_saved_messages_are_personal_and_revoked_with_membership(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, x = map(auth, (alice, bob, outsider))
    cid = client.post("/chats/group", headers=a, json={
        "name":"Bookmark group", "member_ids":[bob["id"]],
    }).raise_for_status().json()["id"]
    other = client.post("/chats/group", headers=a, json={
        "name":"Wrong group", "member_ids":[bob["id"]],
    }).raise_for_status().json()["id"]
    path = f"/chats/{cid}"

    def send(content, **fields):
        return client.post(path+"/messages", headers=a, json={"content":content, **fields}).raise_for_status().json()["id"]

    def saved(headers, **params):
        return client.get("/saved/", headers=headers, params=params).raise_for_status().json()

    def state(headers, mid):
        return client.get(path+f"/messages/{mid}/saved", headers=headers).raise_for_status().json()

    def toggle(headers, mid, value):
        return client.patch(path+f"/messages/{mid}/saved", headers=headers, json={"saved":value})

    try:
        root = send("Private saved root")
        reply = send("Private saved reply", thread_root_id=root)
        assert state(b, root) == {"saved":False}
        assert toggle(x, root, True).status_code == 404
        assert client.patch(f"/chats/{other}/messages/{root}/saved", headers=b, json={"saved":True}).status_code == 404
        assert toggle(b, root, "true").status_code == 422
        assert toggle(b, root, True).raise_for_status().json() == {"saved":True}
        assert state(b, root) == {"saved":True}
        assert state(a, root) == {"saved":False}
        assert toggle(b, root, True).raise_for_status().json() == {"saved":True}
        assert len(saved(b)["messages"]) == 1
        assert toggle(b, reply, True).raise_for_status().json() == {"saved":True}
        page = saved(b, limit=1)
        assert page["messages"][0]["message_id"] == reply and page["messages"][0]["thread_root_id"] == root
        assert saved(b, cursor=page["next_cursor"])["messages"][0]["message_id"] == root
        assert saved(a)["messages"] == saved(x)["messages"] == []
        # Personal preference is independent of archived read-only state.
        client.patch(path+"/archive", headers=a, json={"archived":True}).raise_for_status()
        assert toggle(b, reply, False).raise_for_status().json() == {"saved":False}
        assert toggle(b, reply, False).raise_for_status().json() == {"saved":False}
        assert toggle(b, reply, True).raise_for_status().json() == {"saved":True}
        client.patch(path+"/archive", headers=a, json={"archived":False}).raise_for_status()
        client.delete(path+f"/messages/{root}", headers=a).raise_for_status()
        assert [item["message_id"] for item in saved(b)["messages"]] == [reply]
        assert toggle(b, root, True).status_code == 404
        client.delete(path+f"/members/{bob['id']}", headers=a).raise_for_status()
        assert saved(b)["messages"] == []
        assert toggle(b, reply, True).status_code == 404
        client.post(path+"/members", headers=a, json={"user_id":bob["id"]}).raise_for_status()
        assert state(b, reply) == {"saved":False}
        assert saved(b)["messages"] == []
    finally:
        client.patch(path+"/archive", headers=a, json={"archived":False})
        for chat in (cid, other):
            client.delete(f"/chats/{chat}", headers=a).raise_for_status()


def test_save_event_only_reaches_own_devices(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice), auth(bob)
    cid = client.post("/chats/group", headers=a, json={"name":"Saved event","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    mid = client.post(path+"/messages", headers=a, json={"content":"Personal"}).raise_for_status().json()["id"]
    try:
        with open_device(client,b) as one, open_device(client,b) as two, open_device(client,a) as peer:
            for socket in (one, two, peer):
                socket.send("ping:sync")
                until_event(socket,"pong")
            client.patch(path+f"/messages/{mid}/saved", headers=b, json={"saved":True}).raise_for_status()
            for socket in (one,two):
                assert until_event(socket,"saved_messages_updated") == {"type":"saved_messages_updated","user_id":bob["id"]}
            deadline = time.monotonic() + .6
            while time.monotonic() < deadline:
                try:
                    event = json.loads(peer.recv(timeout=max(.01,deadline-time.monotonic())))
                except TimeoutError:
                    break
                assert event["type"] != "saved_messages_updated"
    finally:
        client.delete(path, headers=a).raise_for_status()
