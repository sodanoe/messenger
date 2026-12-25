"""Machine tokens are scoped, revocable and never human credentials."""
from uuid import uuid4

import httpx
import pytest

from tests.support.api import auth, create_channel, get_chat


@pytest.fixture
def v1(client):
    base = str(client.base_url).rstrip("/")
    if not base.endswith("/api/v1"):
        base += "/api/v1"
    with httpx.Client(base_url=base, timeout=10) as api:
        yield api


def create_bot(client, admin, name=None):
    response = client.post("/admin/bots", headers=admin, json={"username": name or "bot_" + uuid4().hex[:12]})
    assert response.status_code == 201, response.text
    return response.json()


def issue(client, admin, bot, scopes):
    response = client.post(f"/admin/bots/{bot['id']}/tokens", headers=admin,
                           json={"name": "QA integration", "scopes": scopes, "ttl_days": 7})
    assert response.status_code == 201, response.text
    return response.json()


def test_bot_scopes_membership_history_and_lifecycle(v1, admin_token, make_user):
    client = v1
    alice, bob = make_user(), make_user()
    a, b, admin = auth(alice), auth(bob), auth(admin_token)
    assert client.get("/admin/bots", headers=a).status_code == 403
    assert client.post("/admin/bots", headers=a, json={"username":"qa_bot"}).status_code == 403
    bot, other = create_bot(client, admin), create_bot(client, admin)
    bot_path = f"/admin/bots/{bot['id']}"
    channel = create_channel(client, a, "bot-" + uuid4().hex[:12], visibility="private")["id"]
    outsider = create_channel(client, b, "secret-" + uuid4().hex[:12], visibility="private")["id"]
    group = client.post("/chats/group", headers=a, json={"name":"Bot QA", "member_ids":[bot["id"]]}).raise_for_status().json()["id"]
    try:
        assert client.post("/admin/bots", headers=admin, json={"username":bot["username"]}).status_code == 409
        assert client.post("/admin/bots", headers=admin, json={"username":alice["username"]}).status_code == 409
        assert client.post("/auth/login", json={"username": bot["username"], "password": "!non-interactive-bot"}).status_code == 401
        assert client.patch(f"/admin/users/{bot['id']}/role", headers=admin, json={"role":"admin"}).status_code == 409
        assert client.patch(f"/chats/{group}/members/{bot['id']}/role", headers=a, json={"role":"admin"}).status_code == 409
        assert client.post(f"/chats/{channel}/members", headers=a, json={"user_id":bot["id"]}).status_code == 201
        assert client.patch(f"/channels/{channel}/ownership", headers=a, json={"user_id":bot["id"]}).status_code == 409
        directory = client.get("/users/directory", params={"q": bot["username"]}, headers=a).raise_for_status().json()
        assert directory["users"] == [{"id":bot["id"], "is_bot":True, "username":bot["username"], "avatar_url":None}]
        members = client.get(f"/chats/{channel}/members", headers=a).raise_for_status().json()["members"]
        assert next(m for m in members if m["id"]==bot["id"])["is_bot"] is True
        assert client.get("/admin/users", params={"q":bot["username"]}, headers=admin).json()["users"] == []
        assert client.post(bot_path+"/tokens", headers=admin, json={"name":"bad", "scopes":["admin"]}).status_code == 422
        assert client.post(bot_path+"/tokens", headers=admin, json={"name":"bad", "scopes":["messages:read"]*2}).status_code == 422

        write = issue(client, admin, bot, ["messages:write"])
        read = issue(client, admin, bot, ["messages:read","chats:read"])
        w, r = auth(write["token"]), auth(read["token"])
        keys = client.get(bot_path+"/tokens", headers=admin).raise_for_status().json()["tokens"]
        assert {k["id"] for k in keys} == {write["id"],read["id"]}
        assert all("token" not in k and "token_hash" not in k for k in keys)
        assert all(write["token"] not in str(k) for k in keys)
        assert client.get("/users/me", headers=w).status_code == 401
        assert client.post("/auth/ws/ticket", headers=w).status_code == 401
        assert client.get("/admin/bots", headers=w).status_code == 401
        assert client.get("/bot/chats", headers=admin).status_code == 401
        assert client.get("/bot/chats", headers=w).status_code == 403
        assert client.get(f"/bot/chats/{channel}/messages", headers=w).status_code == 403
        chats = client.get("/bot/chats",headers=r).raise_for_status().json()["chats"]
        assert {item["id"] for item in chats} == {channel,group}
        assert all("last_message" not in item for item in chats)
        assert client.get(f"/bot/chats/{outsider}/messages", headers=r).status_code == 403
        request = {"client_id":str(uuid4()), "content":"Bot message"}
        for headers,cid,code in [(r,channel,403),(w,outsider,403)]:
            assert client.post(f"/bot/chats/{cid}/messages",headers=headers,json=request).status_code == code
        assert client.post(f"/bot/chats/{channel}/messages",headers=w,json={"content":"Missing UUID"}).status_code == 422
        assert client.post(f"/bot/chats/{channel}/messages",headers=w,json={**request,"reply_to_id":1}).status_code == 403
        msg=client.post(f"/bot/chats/{channel}/messages",headers=w,json=request).raise_for_status().json()
        retry=client.post(f"/bot/chats/{channel}/messages",headers=w,json=request).raise_for_status().json()
        assert retry["id"]==msg["id"] and retry["deduplicated"] is True
        assert set(msg)=={"id","chat_id","client_id","created_at","deduplicated"}
        history=client.get(f"/bot/chats/{channel}/messages",headers=r).raise_for_status().json()["messages"]
        assert len(history)==1 and history[0]["sender_is_bot"] is True and history[0]["sender_id"]==bot["id"]
        assert get_chat(client,a,channel)["has_unread"] is True
        assert client.delete(f"/admin/bots/{other['id']}/tokens/{write['id']}",headers=admin).status_code == 404
        client.delete(f"{bot_path}/tokens/{write['id']}",headers=admin).raise_for_status()
        assert client.post(f"/bot/chats/{channel}/messages",headers=w,json=request).status_code==401
        client.patch(bot_path+"/active",headers=admin,json={"active":False}).raise_for_status()
        assert client.get("/bot/chats",headers=r).status_code==401
        assert client.post(bot_path+"/tokens",headers=admin,json={"name":"no","scopes":["chats:read"]}).status_code==409
        client.patch(bot_path+"/active",headers=admin,json={"active":True}).raise_for_status()
        assert client.get("/bot/chats",headers=r).status_code==401  # no stale key revival
        assert client.get(f"/chats/{channel}/messages",headers=a,params={"mark_read":False}).json()["messages"][0]["id"]==msg["id"]
        new=issue(client,admin,bot,["messages:read"])
        client.delete(f"/chats/{channel}/members/{bot['id']}",headers=a).raise_for_status()
        assert client.get(f"/bot/chats/{channel}/messages",headers=auth(new["token"])).status_code==403
    finally:
        client.patch(bot_path+"/active",headers=admin,json={"active":False})
        client.patch(f"/admin/bots/{other['id']}/active",headers=admin,json={"active":False})
        for headers,cid in [(a,channel),(a,group),(b,outsider)]:
            client.delete(f"/chats/{cid}",headers=headers)


def test_bot_direct_presence_and_idempotent_thread(v1, admin_token, make_user):
    client = v1
    alice=make_user()
    a,admin=auth(alice),auth(admin_token)
    bot=create_bot(client,admin)
    bot_path=f"/admin/bots/{bot['id']}"
    try:
        human=client.post("/chats/direct/messages",headers=a,json={
            "user_id":bot["id"],"content":"Hello bot","client_id":str(uuid4()),
        }).raise_for_status().json()
        chat=human["chat_id"]
        key=issue(client,admin,bot,["messages:read","messages:write"])
        headers=auth(key["token"])
        payload={"content":"Reply from bot","client_id":str(uuid4()),"thread_root_id":human["id"]}
        result=client.post(f"/bot/chats/{chat}/messages",headers=headers,json=payload).raise_for_status().json()
        again=client.post(f"/bot/chats/{chat}/messages",headers=headers,json=payload).raise_for_status().json()
        assert result["id"]==again["id"] and again["deduplicated"] is True
        data=get_chat(client,a,chat)
        assert data["peer_is_bot"] is True and data["is_online"] is False and data["last_seen_at"] is None
        thread=client.get(f"/chats/{chat}/threads/{human['id']}/messages",headers=a).raise_for_status().json()
        assert any(m["sender_is_bot"] and m["id"]==result["id"] for m in thread["messages"])
        client.post(f"/contacts/{bot['id']}/block",headers=a).raise_for_status()
        assert client.post(f"/bot/chats/{chat}/messages",headers=headers,json={**payload,"client_id":str(uuid4())}).status_code==403
    finally:
        client.patch(bot_path+"/active",headers=admin,json={"active":False})
