"""Unconfigured installations make no outgoing requests and reject creation."""
from uuid import uuid4

from tests.support.api import auth


def test_outgoing_webhooks_disabled_by_default(client,admin_token,make_user):
    a,admin=auth(make_user()),auth(admin_token)
    bot=client.post("/admin/bots",headers=admin,json={"username":"outgoing_"+uuid4().hex[:8]}).raise_for_status().json()
    path=f"/admin/bots/{bot['id']}"
    chat=client.post("/chats/group",headers=a,json={"name":"Outgoing QA","member_ids":[bot["id"]]}).raise_for_status().json()["id"]
    try:
        assert client.get(path+"/outgoing-webhooks",headers=a).status_code==403
        listing=client.get(path+"/outgoing-webhooks",headers=admin).raise_for_status().json()
        assert listing["webhooks"]==[]
        # Never create a live external destination in integration tests. If an
        # operator explicitly configured allowed hosts, use a forbidden one.
        result=client.post(path+"/outgoing-webhooks",headers=admin,json={
            "chat_id":chat,"name":"Disabled QA","target_url":"http://127.0.0.1/","trigger":"!qa",
        })
        assert result.status_code==(422 if listing["allowed_hosts"] else 409)
        assert client.post(f"/chats/{chat}/messages",headers=a,json={"content":"!qa still works"}).status_code==201
        assert client.get(path+"/outgoing-webhooks",headers=admin).json()["webhooks"]==[]
    finally:
        client.patch(path+"/active",headers=admin,json={"active":False})
        client.delete(f"/chats/{chat}",headers=a)
