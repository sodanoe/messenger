"""Last seen records real presence; visibility is an independent private setting."""
from datetime import datetime, timezone
import time

from tests.support.api import auth
from tests.support.realtime import open_device, until_event


def test_last_seen_multidevice_privacy_and_blocks(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, x = map(auth, (alice, bob, outsider))
    client.post("/contacts", headers=a, json={"username":bob["username"]}).raise_for_status()
    cid = client.post("/chats/direct", headers=a, json={"user_id":bob["id"]}).raise_for_status().json()["id"]

    def chat(headers, chat_id=cid):
        return next(c for c in client.get("/chats/", headers=headers).raise_for_status().json()["chats"] if c["id"] == chat_id)

    def contact(headers):
        return next(c for c in client.get("/contacts", headers=headers).raise_for_status().json() if c["contact_user_id"] == bob["id"])

    def await_state(predicate):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            value = chat(a)
            if predicate(value):
                return value
            time.sleep(.12)
        raise AssertionError(chat(a))

    def preference(value):
        return client.patch("/users/me/presence", headers=b, json={"show_last_seen":value})

    try:
        # Legacy profile last_seen is populated at registration; actual
        # presence is intentionally unknown until the first WS connection.
        assert client.get("/users/me", headers=b).raise_for_status().json()["show_last_seen"] is True
        assert not chat(a)["is_online"] and chat(a)["last_seen_at"] is None
        assert preference("false").status_code == 422
        assert client.patch("/users/me/presence", headers=b, json={"show_last_seen":False,"user_id":alice["id"]}).status_code == 422
        assert client.patch("/users/me/presence", json={"show_last_seen":False}).status_code == 401
        before = datetime.now(timezone.utc)
        with open_device(client,a) as watcher:
            with open_device(client,b) as first, open_device(client,b) as second:
                for device in (watcher, first, second):
                    device.send("ping:sync")
                    until_event(device, "pong")
                await_state(lambda c: c["is_online"])
                assert chat(a)["last_seen_at"] is None
                first.close()
                second.send("ping:sync")
                until_event(second,"pong")
                assert chat(a)["is_online"]
                assert chat(a)["last_seen_at"] is None
                # Hiding timestamp never turns off ordinary presence.
                assert preference(False).raise_for_status().json() == {"show_last_seen":False}
                assert chat(a)["is_online"]
                assert preference(True).raise_for_status().json() == {"show_last_seen":True}
            seen = await_state(lambda c: not c["is_online"] and c["last_seen_at"] is not None)["last_seen_at"]
            stamp = datetime.fromisoformat(seen)
            assert before <= stamp <= datetime.now(timezone.utc)
            assert contact(a)["last_seen_at"] == seen
            # Changing ordinary profile text must not advance presence.
            client.patch("/users/me", headers=b, json={"username":bob["username"],"status":"Not presence"}).raise_for_status()
            assert chat(a)["last_seen_at"] == seen
            assert preference(False).raise_for_status().json() == {"show_last_seen":False}
            assert chat(a)["last_seen_at"] is None
            assert contact(a)["last_seen_at"] is None
            # The event tells clients to refetch, never publishes the timestamp.
            event = until_event(watcher,"presence_privacy_updated")
            assert set(event) == {"type","user_id"} and event["user_id"] == bob["id"]
            assert preference(True).raise_for_status().json() == {"show_last_seen":True}
            assert chat(a)["last_seen_at"] == seen
            # Nonmutual direct members and blocked contacts never see it.
            outsider_chat = client.post("/chats/direct", headers=x, json={"user_id":bob["id"]}).raise_for_status().json()["id"]
            try:
                assert chat(x, outsider_chat)["last_seen_at"] is None
            finally:
                client.delete(f"/chats/{outsider_chat}", headers=x).raise_for_status()
            client.post(f"/users/{bob['id']}/block", headers=a).raise_for_status()
            assert chat(a)["last_seen_at"] is None
            assert contact(a)["last_seen_at"] is None
    finally:
        client.delete(f"/users/{bob['id']}/block", headers=a)
        client.delete(f"/chats/{cid}", headers=a).raise_for_status()
