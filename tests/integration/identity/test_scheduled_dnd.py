"""Private daily schedules, independent of temporary silence and delivery."""
import json
from datetime import datetime
import os

import httpx
from tests.support.api import auth
from tests.support.realtime import open_device


def test_daily_schedule_validation_privacy_and_independent_timer(client, make_user):
    alice,bob=make_user(),make_user()
    a,b=auth(alice),auth(bob)
    path="/users/me/dnd"
    patch=path+"/schedule"
    schedule={"start_minute":1320,"end_minute":480,"timezone":"Europe/Amsterdam"}
    assert client.patch(patch,json={"schedule":schedule}).status_code==401
    assert client.get(path,headers=a).raise_for_status().json()["dnd_schedule"] is None
    for invalid in (
        {**schedule,"start_minute":True}, {**schedule,"start_minute":1440},
        {**schedule,"end_minute":1320}, {**schedule,"end_minute":-1},
        {**schedule,"timezone":"../../etc/passwd"}, {**schedule,"timezone":"Unknown/Zone"},
        {**schedule,"timezone":"right/UTC"}, {**schedule,"user_id":bob["id"]},
    ):
        assert client.patch(patch,headers=a,json={"schedule":invalid}).status_code==422
    assert client.patch(patch,headers=a,json={"schedule":schedule,"user_id":bob["id"]}).status_code==422
    timed=client.patch(path,headers=a,json={"minutes":30}).raise_for_status().json()["dnd_until"]
    response=client.patch(patch,headers=a,json={"schedule":schedule}).raise_for_status()
    assert response.headers["cache-control"]=="private, no-store"
    assert response.json()["dnd_schedule"]==schedule
    peer=client.get(path,headers=b).raise_for_status().json()
    assert peer["dnd_schedule"] is None and peer["dnd_until"] is None
    second=os.getenv("SECOND_BASE_URL") or str(client.base_url)
    with httpx.Client(base_url=second,timeout=10) as other:
        data=other.get(path,headers=a).raise_for_status().json()
        assert data["dnd_until"]==timed and data["dnd_schedule"]==schedule
        assert datetime.fromisoformat(data["dnd_server_time"]).tzinfo
    profile=client.get("/users/me",headers=a).raise_for_status().json()
    assert profile["dnd_schedule"]==schedule
    directory=client.get("/users/search",headers=b,params={"q":alice["username"]}).raise_for_status().json()
    assert all("dnd_schedule" not in row for row in directory)
    client.patch(path,headers=a,json={"minutes":0}).raise_for_status()
    assert client.get(path,headers=a).raise_for_status().json()["dnd_schedule"]==schedule
    timed=client.patch(path,headers=a,json={"minutes":60}).raise_for_status().json()["dnd_until"]
    client.patch(patch,headers=a,json={"schedule":None}).raise_for_status()
    data=client.get(path,headers=a).raise_for_status().json()
    assert data["dnd_until"]==timed and data["dnd_schedule"] is None


def test_schedule_change_actor_only_realtime(client, make_user):
    alice,bob=make_user(),make_user()
    a,b=auth(alice),auth(bob)
    schedule={"start_minute":60,"end_minute":120,"timezone":"UTC"}
    with open_device(client,a) as first, open_device(client,a) as second, open_device(client,b) as peer:
        for ws in (first,second,peer):
            ws.send("ping:sync")
            while json.loads(ws.recv(timeout=5))["type"]!="pong":
                pass
        client.patch("/users/me/dnd/schedule",headers=a,json={"schedule":schedule}).raise_for_status()
        for ws in (first,second):
            for _ in range(10):
                event=json.loads(ws.recv(timeout=5))
                if event["type"]=="notification_preferences_updated":
                    assert event=={"type":"notification_preferences_updated","user_id":alice["id"]}
                    break
            else:
                raise AssertionError("Missing actor-only settings refresh")
        peer.send("ping:sync")
        while True:
            event=json.loads(peer.recv(timeout=5))
            assert event["type"]!="notification_preferences_updated"
            if event["type"]=="pong":
                break
