"""Shared pins obey active-chat policy and don't alter personal bookmarks."""
import json
import time

from tests.support.api import auth
from tests.support.realtime import open_device, until_event


def test_pins_are_shared_and_revoke_access(client, make_user):
    alice,bob,outsider = make_user(),make_user(),make_user()
    a,b,x = map(auth,(alice,bob,outsider))
    cid = client.post("/chats/group", headers=a, json={"name":"Shared pins","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{cid}"

    def send(content, **fields):
        return client.post(path+"/messages", headers=a, json={"content":content, **fields}).raise_for_status().json()["id"]

    def pin(headers, mid, value):
        return client.patch(path+f"/messages/{mid}/pinned", headers=headers, json={"pinned":value})

    def listing(headers):
        return client.get(path+"/pins",headers=headers).raise_for_status().json()

    try:
        root = send("Shared root")
        reply = send("Shared reply",thread_root_id=root)
        assert not listing(b)["messages"]
        assert pin(x,root,True).status_code == 404
        assert client.get(path+"/pins",headers=x).status_code == 404
        assert pin(b,root,"true").status_code == 422
        assert pin(b,root,True).raise_for_status().json() == {"pinned":True,"can_modify":True}
        assert pin(b,root,True).raise_for_status().json()["pinned"]
        assert len(listing(a)["messages"]) == 1
        assert listing(a)["messages"][0]["pinned_by_username"] == bob["username"]
        assert client.get(path+f"/messages/{root}/saved",headers=b).raise_for_status().json() == {"saved":False}
        assert pin(a,reply,True).raise_for_status().json()["pinned"]
        first = client.get(path+"/pins?limit=1",headers=b).raise_for_status().json()
        assert first["messages"][0]["thread_root_id"] == root
        assert client.get(path+"/pins",headers=b,params={"cursor":first["next_cursor"]}).raise_for_status().json()["messages"][0]["message_id"] == root
        client.patch(path+"/archive",headers=a,json={"archived":True}).raise_for_status()
        assert not listing(b)["can_modify"]
        assert pin(b,root,False).status_code == 409
        assert len(listing(a)["messages"]) == 2
        client.patch(path+"/archive",headers=a,json={"archived":False}).raise_for_status()
        client.delete(path+f"/members/{bob['id']}",headers=a).raise_for_status()
        assert client.get(path+"/pins",headers=b).status_code == 404
        assert pin(b,root,False).status_code == 404
        assert len(listing(a)["messages"]) == 2
        # The pin belongs to the chat, not the former member.
        client.delete("/users/me",headers=b).raise_for_status()
        assert next(item for item in listing(a)["messages"] if item["message_id"]==root)["pinned_by_username"] is None
        client.delete(path+f"/messages/{root}",headers=a).raise_for_status()
        assert [item["message_id"] for item in listing(a)["messages"]] == [reply]
        assert pin(a,root,True).status_code == 404
        assert pin(a,reply,False).raise_for_status().json()["pinned"] is False
        assert pin(a,reply,False).raise_for_status().json()["pinned"] is False
    finally:
        client.patch(path+"/archive",headers=a,json={"archived":False})
        client.delete(path,headers=a).raise_for_status()


def test_shared_pin_event_and_direct_block(client, make_user):
    alice,bob,outsider = make_user(),make_user(),make_user()
    a,b,x = map(auth,(alice,bob,outsider))
    client.post("/contacts",headers=a,json={"username":bob["username"]}).raise_for_status()
    cid = client.post("/chats/direct",headers=a,json={"user_id":bob["id"]}).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    mid = client.post(path+"/messages",headers=a,json={"content":"Shared direct pin"}).raise_for_status().json()["id"]
    try:
        with open_device(client,a) as one, open_device(client,b) as two, open_device(client,x) as stranger:
            for device in (one,two,stranger):
                device.send("ping:sync")
                until_event(device,"pong")
            client.patch(path+f"/messages/{mid}/pinned",headers=b,json={"pinned":True}).raise_for_status()
            assert until_event(one,"pins_updated")["chat_id"] == cid
            assert until_event(two,"pins_updated")["chat_id"] == cid
            deadline=time.monotonic()+.6
            while time.monotonic()<deadline:
                try:
                    event=json.loads(stranger.recv(timeout=max(.01,deadline-time.monotonic())))
                except TimeoutError:
                    break
                assert event["type"] != "pins_updated"
        client.post(f"/users/{bob['id']}/block",headers=a).raise_for_status()
        assert client.get(path+f"/messages/{mid}/pinned",headers=b).raise_for_status().json() == {"pinned":True,"can_modify":False}
        assert client.patch(path+f"/messages/{mid}/pinned",headers=b,json={"pinned":False}).status_code == 403
        assert len(client.get(path+"/pins",headers=a).raise_for_status().json()["messages"]) == 1
    finally:
        client.delete(f"/users/{bob['id']}/block",headers=a)
        client.delete(path,headers=a).raise_for_status()


def test_pin_limit_is_idempotent_at_capacity(client, make_user):
    alice=make_user()
    a=auth(alice)
    cid=client.post("/chats/group",headers=a,json={"name":"Pin limit","member_ids":[]}).raise_for_status().json()["id"]
    path=f"/chats/{cid}"
    try:
        mids=[client.post(path+"/messages",headers=a,json={"content":f"Pin candidate {i}"}).raise_for_status().json()["id"] for i in range(51)]
        for mid in mids[:50]:
            client.patch(path+f"/messages/{mid}/pinned",headers=a,json={"pinned":True}).raise_for_status()
        assert client.patch(path+f"/messages/{mids[0]}/pinned",headers=a,json={"pinned":True}).status_code == 200
        assert client.patch(path+f"/messages/{mids[-1]}/pinned",headers=a,json={"pinned":True}).status_code == 409
        client.patch(path+f"/messages/{mids[0]}/pinned",headers=a,json={"pinned":False}).raise_for_status()
        client.patch(path+f"/messages/{mids[-1]}/pinned",headers=a,json={"pinned":True}).raise_for_status()
        assert len(client.get(path+"/pins",headers=a).raise_for_status().json()["messages"]) == 50
    finally:
        client.delete(path,headers=a).raise_for_status()
