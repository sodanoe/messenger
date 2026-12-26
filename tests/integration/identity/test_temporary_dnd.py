"""Private temporary silence is server-persisted and not delivery suppression."""
import json
from datetime import datetime
import time
from websockets.sync.client import connect

from tests.support.api import auth


def test_temporary_dnd_private_and_preserves_delivery(client, make_user):
    alice,bob=make_user(),make_user()
    a,b=auth(alice),auth(bob)
    path="/users/me/dnd"
    assert client.get(path).status_code==401
    assert client.get(path,headers=a).raise_for_status().json()["dnd_until"] is None
    for bad in ({"minutes":True},{"minutes":-1},{"minutes":10081},{"minutes":30,"user_id":bob["id"]}):
        assert client.patch(path,headers=a,json=bad).status_code==422
    client.patch("/users/me/notifications",headers=a,json={"level":"mentions"}).raise_for_status()
    response=client.patch(path,headers=a,json={"minutes":30}).raise_for_status()
    assert response.headers["cache-control"]=="private, no-store"
    dnd=response.json()
    remaining=(datetime.fromisoformat(dnd["dnd_until"])-datetime.fromisoformat(dnd["dnd_server_time"])).total_seconds()
    assert 1795<remaining<=1800
    assert client.get("/users/me",headers=a).raise_for_status().json()["dnd_until"]==dnd["dnd_until"]
    assert client.get(path,headers=b).raise_for_status().json()["dnd_until"] is None
    profile=client.get("/users/search",headers=b,params={"q":alice["username"]}).raise_for_status().json()
    assert all("dnd_until" not in row for row in profile)
    cid=client.post("/chats/group",headers=a,json={"name":"DND proof","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    try:
        msg=client.post(f"/chats/{cid}/messages",headers=b,json={"content":"Still delivered"}).raise_for_status().json()
        row=next(c for c in client.get("/chats/",headers=a).raise_for_status().json()["chats"] if c["id"]==cid)
        assert row["timeline_has_unread"]
        history=client.get(f"/chats/{cid}/messages?mark_read=false",headers=a).raise_for_status().json()
        assert any(item["id"]==msg["id"] for item in history["messages"])
        assert client.patch(path,headers=a,json={"minutes":0}).raise_for_status().json()["dnd_until"] is None
        assert client.get("/users/me/notifications",headers=a).raise_for_status().json()=={"notification_level":"mentions"}
    finally:
        client.delete(f"/chats/{cid}",headers=a).raise_for_status()


def test_dnd_sync_event_is_actor_only(client, make_user):
    alice,bob=make_user(),make_user()
    a,b=auth(alice),auth(bob)
    base=str(client.base_url).rstrip("/").replace("http","ws",1)
    def socket(headers):
        ticket=client.post("/auth/ws/ticket",headers=headers).raise_for_status().json()["ticket"]
        return connect(base+"/ws?ticket="+ticket)
    def events(ws,timeout):
        deadline=time.monotonic()+timeout
        result=[]
        while time.monotonic()<deadline:
            try:
                event=json.loads(ws.recv(timeout=max(.01,deadline-time.monotonic())))
            except TimeoutError:
                break
            if event["type"]=="notification_preferences_updated":
                result.append(event)
        return result
    with socket(a) as first,socket(a) as second,socket(b) as peer:
        for ws in (first,second,peer):
            ws.send("ping:sync")
            while json.loads(ws.recv(timeout=5))["type"]!="pong":
                pass
        client.patch("/users/me/dnd",headers=a,json={"minutes":60}).raise_for_status()
        expected=[{"type":"notification_preferences_updated","user_id":alice["id"]}]
        assert events(first,1.5)==expected
        assert events(second,1.5)==expected
        assert events(peer,.7)==[]
