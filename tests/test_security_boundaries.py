"""Second-pass input and reaction resource boundary checks."""
import uuid

from tests.test_review_regressions import auth


def test_overflow_ids_and_query_bounds(client, make_user):
    user = make_user()
    headers = auth(user)
    chat = client.post("/chats/group", headers=headers,json={"name":"Bounds QA","member_ids":[]}).raise_for_status().json()["id"]
    huge = 2**31
    try:
        cases = [
            ("GET", f"/chats/{huge}/messages", None),
            ("GET", f"/chats/{chat}/messages?cursor={huge}", None),
            ("GET", f"/chats/{chat}/media?cursor={huge}", None),
            ("GET", f"/channels/{huge}", None),
            ("GET", f"/users/{huge}/avatar", None),
            ("POST", "/chats/direct", {"user_id":huge}),
            ("POST", f"/chats/{chat}/members", {"user_id":huge}),
            ("POST", f"/chats/{chat}/messages", {"media_id":huge}),
            ("POST", f"/chats/{chat}/messages", {"content":"x","reply_to_id":huge}),
            ("DELETE", f"/chats/{chat}/messages/{huge}", None),
            ("POST", "/chats/group", {"name":"oversized initial membership","member_ids":[user["id"]]*1001}),
            ("GET", "/users/search?q="+"x"*65, None),
        ]
        for method,path,body in cases:
            response=client.request(method,path,headers=headers,json=body)
            assert response.status_code==422,(method,path,response.status_code)
        assert client.patch("/users/me",headers=headers,json={"username":"bad\u202e name","status":""}).status_code==422
        assert client.post("/auth/register",json={"username":" \t ","password":"validpass","invite_code":"INVALID"}).status_code==422
    finally:
        client.delete(f"/chats/{chat}",headers=headers).raise_for_status()


def test_reaction_cap_and_idempotent_no_extra_delivery(client, make_user):
    user = make_user()
    headers=auth(user)
    chat=client.post("/chats/group",headers=headers,json={"name":"Reaction bounds","member_ids":[]}).raise_for_status().json()["id"]
    path=f"/chats/{chat}"
    try:
        message=client.post(path+"/messages",headers=headers,json={"content":"reaction bounds"}).raise_for_status().json()["id"]
        reactions=path+f"/messages/{message}/reactions"
        def cursor():
            return client.get(path+"/messages?mark_read=false",headers=headers).raise_for_status().json()["sync_cursor"]
        values=[chr(0x1F600+i) for i in range(21)]
        for emoji in values[:20]:
            client.post(reactions,headers=headers,json={"emoji":emoji}).raise_for_status()
        before=cursor()
        assert client.post(reactions,headers=headers,json={"emoji":values[0]}).status_code==201
        assert client.delete(reactions+"/"+values[20],headers=headers).status_code==204
        assert cursor()==before
        assert client.post(reactions,headers=headers,json={"emoji":values[20]}).status_code==409
        client.delete(reactions+"/"+values[0],headers=headers).raise_for_status()
        assert client.post(reactions,headers=headers,json={"emoji":":"+uuid.uuid4().hex[:8]+":"}).status_code==404
        assert client.post(reactions,headers=headers,json={"emoji":values[20]}).status_code==201
    finally:
        client.delete(path,headers=headers).raise_for_status()
