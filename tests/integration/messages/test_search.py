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
