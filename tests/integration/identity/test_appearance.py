"""Account typography persists, and another open device gets a private hint."""
import json
import time

from websockets.sync.client import connect

from tests.support.api import auth


def test_font_size_is_private_and_synchronized(client, make_user):
    alice,bob = make_user(),make_user()
    a,b = auth(alice["token"]),auth(bob["token"])
    path="/users/me/appearance"
    base=str(client.base_url).rstrip("/").replace("http","ws",1)

    def ws(headers):
        ticket=client.post("/auth/ws/ticket",headers=headers).raise_for_status().json()["ticket"]
        return connect(base+"/ws?ticket="+ticket)

    def read_hint(socket, timeout):
        deadline=time.monotonic()+timeout
        for _ in range(100):
            try:
                event=json.loads(socket.recv(timeout=max(.01,deadline-time.monotonic())))
            except TimeoutError:
                return None
            if event.get("type")=="appearance_preferences_updated":
                return event
            if time.monotonic()>deadline:
                return None

    assert client.get(path).status_code==401
    assert client.get(path,headers=a).raise_for_status().json()=={"font_size":"default"}
    assert client.patch(path,headers=a,json={"font_size":"large"}).status_code==422
    assert client.patch(path,headers=a,json={"font_size":"smallest","user_id":bob["id"]}).status_code==422
    with ws(a) as first, ws(a) as second, ws(b) as stranger:
        for socket in (first,second,stranger):
            socket.send("ping:sync")
            while json.loads(socket.recv(timeout=5))["type"]!="pong":
                pass
        result=client.patch(path,headers=a,json={"font_size":"smaller"}).raise_for_status()
        assert result.json()=={"font_size":"smaller"}
        assert result.headers["cache-control"]=="private, no-store"
        expected={"type":"appearance_preferences_updated","user_id":alice["id"]}
        assert read_hint(first,2)==expected
        assert read_hint(second,2)==expected
        assert read_hint(stranger,.4) is None
        assert client.get("/users/me",headers=a).raise_for_status().json()["font_size"]=="smaller"
        assert client.get(path,headers=b).raise_for_status().json()=={"font_size":"default"}
    assert client.patch(path,headers=a,json={"font_size":"smallest"}).raise_for_status().json()=={"font_size":"smallest"}
    assert client.get("/users/me",headers=a).raise_for_status().json()["font_size"]=="smallest"
