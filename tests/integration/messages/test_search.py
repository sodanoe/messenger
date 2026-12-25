"""Encrypted full-history search, bounded work and current member ACL."""
import uuid

from tests.support.api import create_channel as create
from tests.support.api import auth




def test_search_member_acl_deleted_thread_and_cursor(client, make_user):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = map(auth, (owner, peer, outsider))
    slug = "search-" + uuid.uuid4().hex[:12]
    public = create(client, a, slug)["id"]
    private = create(client, a, slug + "-private", "private")["id"]
    word = "Straße" + uuid.uuid4().hex[:8]
    q = word.casefold()

    def post(cid, content, **extra):
        return client.post(f"/chats/{cid}/messages", headers=a, json={"content": content, **extra}).raise_for_status().json()["id"]

    def search(headers, **extra):
        return client.post("/search/messages", headers=headers, json={"q": q, **extra})

    try:
        root = post(public, word + " root")
        reply = post(public, word + " reply", thread_root_id=root)
        deleted = post(public, word + " deleted")
        secret = post(private, word + " private")
        client.delete(f"/chats/{public}/messages/{deleted}", headers=a).raise_for_status()
        assert search(b, chat_id=public).status_code == 403
        assert search(c, chat_id=private).status_code == 403
        assert search(c).raise_for_status().json()["results"] == []
        assert client.get(f"/chats/{public}/mentionable", headers=b, params={"q": owner["username"]}).status_code == 403
        client.post(f"/channels/{public}/join", headers=b).raise_for_status()
        first = search(b, limit=1).raise_for_status().json()
        assert first["results"][0]["message_id"] == reply
        assert first["results"][0]["thread_root_id"] == root
        second = search(b, cursor=first["next_cursor"]).raise_for_status().json()
        assert [x["message_id"] for x in second["results"]] == [root]
        all_results = search(a).raise_for_status().json()["results"]
        assert {x["message_id"] for x in all_results} == {root, reply, secret}
        assert [x["message_id"] for x in search(a, chat_id=private).raise_for_status().json()["results"]] == [secret]
        client.delete(f"/channels/{public}/membership", headers=b).raise_for_status()
        assert search(b).raise_for_status().json()["results"] == []
        assert search(a, q="   ").status_code == 422
        assert search(a, cursor=0).status_code == 422
        assert search(a, limit=101).status_code == 422
        assert client.post("/search/messages", json={"q": q}).status_code == 401
    finally:
        for cid in (public,private):
            client.delete(f"/chats/{cid}", headers=a).raise_for_status()


def test_search_filters_dates_authors_and_file_names(client, make_user):
    from datetime import datetime, timedelta
    from tests.support.media import make_jpeg_bytes

    alice,bob,outsider=make_user(),make_user(),make_user()
    a,b,x=map(auth,(alice,bob,outsider))
    cid=client.post("/chats/group",headers=a,json={"name":"Filtered search","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    path=f"/chats/{cid}"

    def search(headers,**fields):
        return client.post("/search/messages",headers=headers,json=fields)

    def send(headers,**fields):
        return client.post(path+"/messages",headers=headers,json=fields).raise_for_status().json()

    try:
        first=send(a,content="Common alpha")
        second=send(b,content="Common beta")
        root=send(a,content="Image root")
        file=client.post("/media/files",headers=b,files={"file":("Budget-100%.txt",b"data","text/plain")}).raise_for_status().json()
        reply=send(b,content="",media_id=file["id"],thread_root_id=root["id"])
        image=client.post("/media/upload",headers=a,files={"file":("photo.jpg",make_jpeg_bytes(),"image/jpeg")}).raise_for_status().json()
        pic=send(a,content="Common photo",media_id=image["id"])
        # Text and literal case-insensitive author substring combine before scanning.
        result=search(a,q="common",chat_id=cid,sender="@"+bob["username"].upper()).raise_for_status().json()
        assert [m["message_id"] for m in result["results"]]==[second["id"]]
        assert result["scanned"]==2  # both of Bob's messages, not the whole chat
        # A filter alone is useful for file/image discovery, even without captions.
        items=search(a,chat_id=cid,attachment="file").raise_for_status().json()["results"]
        assert [m["message_id"] for m in items]==[reply["id"]]
        assert items[0]["attachment_kind"]=="file" and items[0]["file_name"]=="Budget-100%.txt"
        assert items[0]["thread_root_id"]==root["id"]
        assert [m["message_id"] for m in search(a,q="100%",chat_id=cid).raise_for_status().json()["results"]]==[reply["id"]]
        assert [m["message_id"] for m in search(b,attachment="image",chat_id=cid).raise_for_status().json()["results"]]==[pic["id"]]
        assert len(search(a,chat_id=cid,attachment="any").raise_for_status().json()["results"])==2
        assert len(search(a,chat_id=cid,attachment="none").raise_for_status().json()["results"])==3
        assert search(x,attachment="file").raise_for_status().json()["results"]==[]
        assert search(x,chat_id=cid,attachment="file").status_code==403
        since=datetime.fromisoformat(first["created_at"])
        until=datetime.fromisoformat(second["created_at"])
        assert [m["message_id"] for m in search(a,chat_id=cid,since=since.isoformat(),until=until.isoformat()).raise_for_status().json()["results"]]==[first["id"]]
        assert search(a,chat_id=cid,since=(until+timedelta(days=1)).isoformat()).raise_for_status().json()["results"]==[]
        assert search(a,since=until.isoformat(),until=since.isoformat()).status_code==422
        assert search(a,since="2026-12-25T00:00:00").status_code==422
        assert search(a,q="   ").status_code==422
        assert search(a,attachment="invalid").status_code==422
        # Filter-only pagination uses only one bounded page of candidates.
        page=search(a,chat_id=cid,attachment="any",limit=1).raise_for_status().json()
        assert page["scanned"]==1 and page["results"][0]["message_id"]==pic["id"]
        next_page=search(a,chat_id=cid,attachment="any",cursor=page["next_cursor"]).raise_for_status().json()
        assert next_page["results"][0]["message_id"]==reply["id"]
    finally:
        client.delete(path,headers=a).raise_for_status()
