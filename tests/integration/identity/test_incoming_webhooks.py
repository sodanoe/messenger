"""Write-only webhook keys are permanently bound to one live bot membership."""
from uuid import uuid4

import httpx
import pytest

from tests.support.api import auth, create_channel


@pytest.fixture
def v1(client):
    base = str(client.base_url).rstrip("/")
    if not base.endswith("/api/v1"):
        base += "/api/v1"
    with httpx.Client(base_url=base, timeout=10) as api:
        yield api


def test_incoming_fixed_conversation_scope_idempotency_and_revocation(v1,admin_token,make_user):
    a,b,admin=auth(make_user()),auth(make_user()),auth(admin_token)
    bot=v1.post("/admin/bots",headers=admin,json={"username":"hookbot_"+uuid4().hex[:8]}).raise_for_status().json()
    bot_id=bot["id"]
    path=f"/admin/bots/{bot_id}"
    target=create_channel(v1,a,"hook-"+uuid4().hex[:10],visibility="private")["id"]
    other=create_channel(v1,b,"other-"+uuid4().hex[:10],visibility="private")["id"]
    try:
        v1.post(f"/chats/{target}/members",headers=a,json={"user_id":bot_id}).raise_for_status()
        assert v1.get(path+"/webhooks",headers=a).status_code==403
        assert v1.post(path+"/webhooks",headers=a,json={"chat_id":target,"name":"No"}).status_code==403
        direct=v1.post("/chats/direct/messages",headers=a,json={
            "user_id":bot_id,"content":"Hello bot","client_id":str(uuid4()),
        }).raise_for_status().json()["chat_id"]
        assert v1.post(path+"/webhooks",headers=admin,json={"chat_id":direct,"name":"No direct"}).status_code==404
        choices=v1.get(path+"/webhook-chats",headers=admin).raise_for_status().json()["chats"]
        assert [row["id"] for row in choices]==[target]
        assert v1.post(path+"/webhooks",headers=admin,json={"chat_id":other,"name":"No"}).status_code==404
        hook=v1.post(path+"/webhooks",headers=admin,json={"chat_id":target,"name":"QA","ttl_days":7}).raise_for_status().json()
        h=auth(hook["token"])
        assert hook["chat_id"]==target and hook["prefix"]==hook["token"][:18]
        listing=v1.get(path+"/webhooks",headers=admin).raise_for_status().json()["webhooks"]
        assert len(listing)==1 and "token" not in listing[0] and "token_hash" not in listing[0]
        assert v1.get("/users/me",headers=h).status_code==401
        assert v1.get("/bot/chats",headers=h).status_code==401
        assert v1.get(path+"/webhooks",headers=h).status_code==401
        bot_key=v1.post(path+"/tokens",headers=admin,json={"name":"Bot","scopes":["messages:write"]}).raise_for_status().json()
        body={"event_id":"backup-1","text":"Backup completed"}
        assert v1.post("/hooks/incoming",headers=auth(bot_key["token"]),json=body).status_code==401
        assert v1.post("/hooks/incoming",headers=h,json={**body,"chat_id":other}).status_code==422
        assert v1.post("/hooks/incoming",headers=h,json={"event_id":" ","text":"No"}).status_code==422
        first=v1.post("/hooks/incoming",headers=h,json=body).raise_for_status().json()
        retry=v1.post("/hooks/incoming",headers=h,json=body).raise_for_status().json()
        assert first=={"id":retry["id"],"deduplicated":False}
        assert retry["deduplicated"] is True
        assert v1.post("/hooks/incoming",headers=h,json={**body,"text":"Changed"}).status_code==409
        messages=v1.get(f"/chats/{target}/messages",headers=a,params={"mark_read":False}).raise_for_status().json()["messages"]
        assert len(messages)==1 and messages[0]["id"]==first["id"] and messages[0]["sender_is_bot"] is True
        assert v1.get(f"/chats/{other}/messages",headers=b).json()["messages"]==[]
        # Distinct credentials scope the same provider event ID independently.
        second=v1.post(path+"/webhooks",headers=admin,json={"chat_id":target,"name":"QA2"}).raise_for_status().json()
        h2=auth(second["token"])
        second_id=v1.post("/hooks/incoming",headers=h2,json=body).raise_for_status().json()["id"]
        assert second_id!=first["id"]
        v1.patch(f"/chats/{target}/archive",headers=a,json={"archived":True}).raise_for_status()
        assert v1.post("/hooks/incoming",headers=h2,json={**body,"event_id":"new"}).status_code==409
        v1.patch(f"/chats/{target}/archive",headers=a,json={"archived":False}).raise_for_status()
        v1.delete(f"{path}/webhooks/{hook['id']}",headers=admin).raise_for_status()
        assert v1.post("/hooks/incoming",headers=h,json=body).status_code==401
        v1.patch(path+"/active",headers=admin,json={"active":False}).raise_for_status()
        assert v1.post("/hooks/incoming",headers=h2,json=body).status_code==401
        v1.patch(path+"/active",headers=admin,json={"active":True}).raise_for_status()
        assert v1.post("/hooks/incoming",headers=h2,json=body).status_code==401
        third=v1.post(path+"/webhooks",headers=admin,json={"chat_id":target,"name":"QA3"}).raise_for_status().json()
        v1.delete(f"/chats/{target}/members/{bot_id}",headers=a).raise_for_status()
        assert v1.get(path+"/webhooks",headers=admin).raise_for_status().json()["webhooks"]==[]
        v1.post(f"/chats/{target}/members",headers=a,json={"user_id":bot_id}).raise_for_status()
        assert v1.post("/hooks/incoming",headers=auth(third["token"]),json=body).status_code==401
        assert q_ids(v1,a,target)=={first["id"],second_id}
    finally:
        v1.patch(path+"/active",headers=admin,json={"active":False})
        v1.delete(f"/chats/{target}",headers=a)
        v1.delete(f"/chats/{other}",headers=b)


def q_ids(client,headers,chat_id):
    return {msg["id"] for msg in client.get(f"/chats/{chat_id}/messages",headers=headers,params={"mark_read":False}).raise_for_status().json()["messages"]}


def test_revoke_and_membership_removal_serialize(v1,admin_token,make_user):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    a,admin=auth(make_user()),auth(admin_token)
    bot=v1.post("/admin/bots",headers=admin,json={"username":"hookrace_"+uuid4().hex[:8]}).raise_for_status().json()
    path=f"/admin/bots/{bot['id']}"
    chat=v1.post("/chats/group",headers=a,json={"name":"Webhook race","member_ids":[bot["id"]]}).raise_for_status().json()["id"]
    try:
        hook=v1.post(path+"/webhooks",headers=admin,json={"chat_id":chat,"name":"Race"}).raise_for_status().json()
        barrier=Barrier(2)
        def revoke():
            barrier.wait(timeout=5)
            return v1.delete(f"{path}/webhooks/{hook['id']}",headers=admin).status_code
        def remove():
            barrier.wait(timeout=5)
            return v1.delete(f"/chats/{chat}/members/{bot['id']}",headers=a).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            revoke_result=pool.submit(revoke)
            remove_result=pool.submit(remove)
            assert revoke_result.result() in (204,404)
            assert remove_result.result()==204
        v1.post(f"/chats/{chat}/members",headers=a,json={"user_id":bot["id"]}).raise_for_status()
        assert v1.post("/hooks/incoming",headers=auth(hook["token"]),json={"event_id":"race","text":"Never sent"}).status_code==401
    finally:
        v1.patch(path+"/active",headers=admin,json={"active":False})
        v1.delete(f"/chats/{chat}",headers=a)


def test_plain_text_webhook_and_runnable_example_client(v1,admin_token,make_user):
    from examples.http_api import ApiClient

    user=make_user()
    a,admin=auth(user),auth(admin_token)
    bot=v1.post("/admin/bots",headers=admin,json={"username":"plainhook_"+uuid4().hex[:8]}).raise_for_status().json()
    path=f"/admin/bots/{bot['id']}"
    chat=v1.post("/chats/group",headers=a,json={"name":"Plain webhook QA","member_ids":[bot["id"]]}).raise_for_status().json()["id"]
    human=None
    try:
        # Exercise the same dependency-free client shipped in examples.
        hook=v1.post(path+"/webhooks",headers=admin,json={"chat_id":chat,"name":"Plain text"}).raise_for_status().json()
        h=auth(hook["token"])
        hook_client=ApiClient(str(v1.base_url),hook["token"])
        one=hook_client.request("/hooks/incoming","POST",{"text":"Build complete"})
        two=hook_client.request("/hooks/incoming","POST",{"text":"Build complete"})
        assert one["id"] != two["id"] and not one["deduplicated"] and not two["deduplicated"]
        third=hook_client.request("/hooks/incoming","POST",{"text":"No explicit ID","event_id":None})
        assert third["id"] not in (one["id"],two["id"]) and not third["deduplicated"]
        assert v1.post("/hooks/incoming",headers=h,json={"text":" ","event_id":None}).status_code==422
        assert v1.post("/hooks/incoming",headers=h,json={"text":"No","chat_id":chat}).status_code==422
        assert v1.post("/hooks/incoming",headers=h,json={"text":"No","event_id":""}).status_code==422

        token=v1.post(path+"/tokens",headers=admin,json={"name":"Example","scopes":["messages:write"]}).raise_for_status().json()["token"]
        bot_client=ApiClient(str(v1.base_url),token)
        bot_message=bot_client.request(f"/bot/chats/{chat}/messages","POST",{"content":"Bot example","client_id":str(uuid4())})
        human=ApiClient(str(v1.base_url))
        human.token=human.request("/auth/login","POST",{"username":user["username"],"password":user["password"]})["access_token"]
        assert any(row["id"]==chat for row in human.request("/chats/")["chats"])
        human_message=human.request(f"/chats/{chat}/messages","POST",{"content":"Client example","client_id":str(uuid4())})
        assert q_ids(v1,a,chat)=={one["id"],two["id"],third["id"],bot_message["id"],human_message["id"]}
        v1.delete(f"{path}/webhooks/{hook['id']}",headers=admin).raise_for_status()
        assert v1.post("/hooks/incoming",headers=h,json={"text":"Revoked"}).status_code==401
    finally:
        if human and human.token:
            human.request("/auth/logout","POST")
        v1.patch(path+"/active",headers=admin,json={"active":False})
        v1.delete(f"/chats/{chat}",headers=a)
