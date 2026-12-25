"""Location metadata grants no access and never changes read state."""
from uuid import uuid4

from tests.support.api import auth


def test_location_membership_deleted_root_and_no_side_effects(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, x = map(auth, (alice, bob, outsider))
    group = client.post("/chats/group", headers=a, json={
        "name":"Permalink", "member_ids":[bob["id"]],
    }).raise_for_status().json()["id"]
    other = client.post("/chats/group", headers=a, json={
        "name":"Another", "member_ids":[bob["id"]],
    }).raise_for_status().json()["id"]
    channel = client.post("/channels/", headers=a, json={
        "name":"Public permalink", "slug":"link-"+uuid4().hex[:8], "visibility":"public",
    }).raise_for_status().json()["id"]

    def send(cid, content, **fields):
        return client.post(f"/chats/{cid}/messages", headers=a, json={"content":content, **fields}).raise_for_status().json()["id"]

    def locate(cid, mid, headers=None):
        return client.get(f"/chats/{cid}/messages/{mid}/location", headers=headers or {})

    def state():
        return next(c for c in client.get("/chats/", headers=b).raise_for_status().json()["chats"] if c["id"] == group)

    try:
        root = send(group, "Root secret")
        reply = send(group, "Reply secret", thread_root_id=root)
        public = send(channel, "Public channel is members only")
        before = state()
        assert locate(group, root, b).raise_for_status().json() == {"chat_id":group,"message_id":root,"thread_root_id":None}
        assert locate(group, reply, b).raise_for_status().json() == {"chat_id":group,"message_id":reply,"thread_root_id":root}
        after = state()
        assert (after["has_unread"], after["read_through"]) == (before["has_unread"], before["read_through"])
        assert locate(group, root).status_code == 401
        expected = locate(group, root, x)
        assert expected.status_code == 404
        for cid, mid, headers in ((other, root, b), (group, public, b), (channel, public, x)):
            denied = locate(cid, mid, headers)
            assert denied.status_code == 404 and denied.json() == expected.json()
        assert locate(group, 2147483648, b).status_code == 422
        client.delete(f"/chats/{group}/messages/{root}", headers=a).raise_for_status()
        assert locate(group, root, b).status_code == 404
        assert locate(group, reply, b).raise_for_status().json()["thread_root_id"] == root
        client.delete(f"/chats/{group}/members/{bob['id']}", headers=a).raise_for_status()
        assert locate(group, reply, b).status_code == 404
    finally:
        for cid in (group, other, channel):
            client.delete(f"/chats/{cid}", headers=a).raise_for_status()
