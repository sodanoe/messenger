"""All message-changing endpoints share an account budget, not history quotas."""
from uuid import uuid4

import httpx
import pytest

from tests.support.api import auth


def assert_rate_limited(response):
    assert response.status_code == 429,response.text
    assert 0 < int(response.headers["Retry-After"]) <= 60
    assert response.json()["detail"]=="Message write rate limit exceeded"


def test_message_rate_limit_is_actor_specific_and_non_destructive(client,make_user,redis_client):
    alice,bob,outsider=make_user(),make_user(),make_user()
    a,b=auth(alice),auth(bob)
    group=client.post("/chats/group",headers=a,json={"name":"Rate QA","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    path=f"/chats/{group}/messages"
    original=client.post(path,headers=a,json={"content":"unchanged"}).raise_for_status().json()["id"]
    key=f"message:write:{alice['id']}"
    try:
        # Seed only this disposable account's fixed-window limiter. Avoid
        # creating hundreds of real rows to prove a single 429.
        redis_client.set(key,100000,ex=60)
        assert_rate_limited(client.post(path,headers=a,json={"content":"blocked write"}))
        assert_rate_limited(client.post("/chats/direct/messages",headers=a,json={
            "user_id":outsider["id"],"content":"no empty DM","client_id":str(uuid4()),
        }))
        assert_rate_limited(client.put(f"{path}/{original}",headers=a,json={"new_content":"blocked edit"}))
        assert_rate_limited(client.delete(f"{path}/{original}",headers=a))
        assert_rate_limited(client.post(f"{path}/{original}/reactions",headers=a,json={"emoji":"👍"}))
        assert_rate_limited(client.delete(f"{path}/{original}/reactions/👍",headers=a))
        assert all(c["other_user_id"]!=outsider["id"] for c in client.get("/chats/",headers=a).json()["chats"])
        assert client.get(path,headers=a,params={"mark_read":False}).raise_for_status().json()["messages"][0]["content"]=="unchanged"
        # Another account, even in the same conversation, is unaffected.
        second=client.post(path,headers=b,json={"content":"Bob can still send"}).raise_for_status().json()["id"]
        assert {m["id"] for m in client.get(path,headers=a,params={"mark_read":False}).json()["messages"]}=={original,second}
        redis_client.delete(key)
        assert client.put(f"{path}/{original}",headers=a,json={"new_content":"allowed edit"}).status_code==200
    finally:
        redis_client.delete(key)
        client.delete(f"/chats/{group}",headers=a).raise_for_status()


@pytest.fixture
def v1(client):
    base=str(client.base_url).rstrip("/")
    if not base.endswith("/api/v1"):
        base+="/api/v1"
    with httpx.Client(base_url=base,timeout=10) as api:
        yield api


def test_machine_keys_share_bot_write_budget_not_read_scope(v1,admin_token,make_user,redis_client):
    a,admin=auth(make_user()),auth(admin_token)
    bot=v1.post("/admin/bots",headers=admin,json={"username":"ratebot_"+uuid4().hex[:8]}).raise_for_status().json()
    bot_id=bot["id"]
    path=f"/admin/bots/{bot_id}"
    group=v1.post("/chats/group",headers=a,json={"name":"Machine rate QA","member_ids":[bot_id]}).raise_for_status().json()["id"]
    key=f"message:write:{bot_id}"
    try:
        tokens=[v1.post(path+"/tokens",headers=admin,json={"name":"QA","scopes":["messages:read","messages:write"]}).raise_for_status().json()["token"] for _ in range(2)]
        hook=v1.post(path+"/webhooks",headers=admin,json={"chat_id":group,"name":"QA"}).raise_for_status().json()["token"]
        redis_client.set(key,100000,ex=60)
        for token in tokens:
            assert_rate_limited(v1.post(f"/bot/chats/{group}/messages",headers=auth(token),json={"content":"No","client_id":str(uuid4())}))
            assert v1.get(f"/bot/chats/{group}/messages",headers=auth(token)).raise_for_status().json()["messages"]==[]
        assert_rate_limited(v1.post("/hooks/incoming",headers=auth(hook),json={"event_id":"no","text":"No"}))
        assert v1.get(f"/chats/{group}/messages",headers=a).raise_for_status().json()["messages"]==[]
        redis_client.delete(key)
        assert v1.post("/hooks/incoming",headers=auth(hook),json={"event_id":"yes","text":"Yes"}).status_code==201
    finally:
        redis_client.delete(key)
        v1.patch(path+"/active",headers=admin,json={"active":False})
        v1.delete(f"/chats/{group}",headers=a).raise_for_status()
