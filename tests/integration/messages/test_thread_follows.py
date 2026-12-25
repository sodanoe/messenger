"""Personal thread subscriptions, keyset paging and current membership ACL."""
import json
import time
from uuid import uuid4

from tests.support.api import auth
from tests.support.realtime import open_device, until_event


def test_follow_inbox_paging_and_membership(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(alice), auth(bob), auth(outsider)
    group = client.post("/chats/group", headers=a, json={"name":"Follow group","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    channel = client.post("/channels/", headers=a, json={"name":"Follow private","slug":"follow-"+uuid4().hex[:8],"visibility":"private"}).raise_for_status().json()["id"]

    def post(cid, headers, content, **fields):
        return client.post(f"/chats/{cid}/messages", headers=headers, json={"content":content, **fields}).raise_for_status().json()["id"]

    def follow(cid, rid, headers, following=True):
        return client.patch(f"/chats/{cid}/threads/{rid}/follow", headers=headers, json={"following":following})

    def inbox(headers, **params):
        return client.get("/threads/following", headers=headers, params=params).raise_for_status().json()

    try:
        root = post(group, b, "Followed root")
        private = post(channel, a, "Private root")
        assert follow(group, root, c).status_code == 404
        assert follow(channel, private, c).status_code == 404
        assert follow(group, private, a).status_code == 404
        for _ in range(2):
            assert follow(group, root, a).status_code == 204
        assert follow(channel, private, a).status_code == 204
        assert inbox(b)["threads"] == [] and inbox(c)["threads"] == []
        assert client.get(f"/chats/{group}/threads/{root}/messages", headers=a).json()["following"]
        assert not client.get(f"/chats/{group}/threads/{root}/messages", headers=b).json()["following"]
        first_page = inbox(a, limit=1)
        assert first_page["threads"][0]["root_id"] == private
        assert first_page["threads"][0]["reply_count"] == 0
        assert first_page["next_cursor"] == private
        assert inbox(a, cursor=private, limit=1)["threads"][0]["root_id"] == root
        reply = post(group, b, "Latest reply", thread_root_id=root)
        assert follow(group, reply, a).status_code == 400
        latest = inbox(a, limit=1)["threads"][0]
        assert latest["root_id"] == root and latest["last_message_id"] == reply
        assert latest["last_preview"] == "Latest reply" and latest["reply_count"] == 1
        assert latest["root_preview"] == "Followed root"
        assert client.get(f"/chats/{group}/threads/", headers=a).json()["threads"][0]["following"]
        assert follow(group, root, b).status_code == 204
        client.delete(f"/chats/{group}/messages/{root}", headers=b).raise_for_status()
        assert inbox(a)["threads"][0]["root_preview"] is None
        assert inbox(a)["threads"][0]["last_preview"] == "Latest reply"
        # Removing membership cascades the preference; rejoin does not resurrect it.
        client.delete(f"/chats/{group}/members/{bob['id']}", headers=a).raise_for_status()
        assert inbox(b)["threads"] == []
        assert follow(group, root, b).status_code == 404
        client.post(f"/chats/{group}/members", headers=a, json={"user_id":bob["id"]}).raise_for_status()
        assert inbox(b)["threads"] == []
        # An archived thread remains readable and can be followed or unfollowed.
        client.patch(f"/chats/{group}/archive", headers=a, json={"archived":True}).raise_for_status()
        assert follow(group, root, a, False).status_code == 204
        assert all(item["root_id"] != root for item in inbox(a)["threads"])
        assert follow(group, root, a).status_code == 204
        assert inbox(a)["threads"][0]["last_message_id"] == reply
        assert inbox(c)["threads"] == []
    finally:
        client.patch(f"/chats/{group}/archive", headers=a, json={"archived":False})
        for cid in (group, channel):
            client.delete(f"/chats/{cid}", headers=a).raise_for_status()


def test_follow_event_is_actor_only(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice), auth(bob)
    cid = client.post("/chats/group", headers=a, json={"name":"Follow event","member_ids":[bob["id"]]}).raise_for_status().json()["id"]
    root = client.post(f"/chats/{cid}/messages", headers=a, json={"content":"Follow me"}).raise_for_status().json()["id"]
    try:
        with open_device(client,a) as one, open_device(client,a) as two, open_device(client,b) as peer:
            for device in (one, two, peer):
                device.send("ping:sync")
                until_event(device, "pong")
            client.patch(f"/chats/{cid}/threads/{root}/follow", headers=a, json={"following":True}).raise_for_status()
            for device in (one, two):
                assert until_event(device,"thread_follow_updated")["root_id"] == root
            deadline = time.monotonic() + 0.7
            while time.monotonic() < deadline:
                try:
                    event = json.loads(peer.recv(timeout=max(0.01, deadline - time.monotonic())))
                except TimeoutError:
                    break
                assert event["type"] != "thread_follow_updated"
            peer.send("ping:sync")
            until_event(peer, "pong")
            assert client.get("/threads/following", headers=b).json()["threads"] == []
    finally:
        client.delete(f"/chats/{cid}", headers=a).raise_for_status()


def test_auto_follow_participants_mentions_and_explicit_opt_out(client, make_user):
    owner, writer, mentioned, newcomer, outsider = [make_user() for _ in range(5)]
    a, b, c, d, x = map(auth,(owner,writer,mentioned,newcomer,outsider))
    cid = client.post("/chats/group", headers=a, json={
        "name":"Automatic follows","member_ids":[user["id"] for user in (writer,mentioned,newcomer)],
    }).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    def follows(headers):
        return {item["root_id"] for item in client.get("/threads/following",headers=headers).raise_for_status().json()["threads"]}
    def send(headers, content, **fields):
        return client.post(path+"/messages", headers=headers, json={"content":content, **fields}).raise_for_status().json()["id"]
    def unfollow(headers, rid):
        client.patch(path+f"/threads/{rid}/follow",headers=headers,json={"following":False}).raise_for_status()
    try:
        root = send(a,"Root")
        assert all(not follows(headers) for headers in (a,b,c,d,x))
        message = {"content":f"@{mentioned['username']} @{outsider['username']}", "thread_root_id":root, "client_id":str(uuid4())}
        reply = client.post(path+"/messages",headers=b,json=message).raise_for_status().json()["id"]
        assert all(root in follows(headers) for headers in (a,b,c))
        assert not follows(d) and not follows(x)
        unfollow(c,root)
        unfollow(a,root)
        unfollow(b,root)
        assert not follows(a) and not follows(b) and not follows(c)
        # Repeated idempotent request and explicit opt-outs are never reverted.
        assert client.post(path+"/messages",headers=b,json=message).raise_for_status().json()["id"] == reply
        send(b,f"Again @{mentioned['username']}",thread_root_id=root)
        assert not follows(a) and not follows(b) and not follows(c)
        client.put(path+f"/messages/{reply}",headers=b,json={"new_content":f"@{newcomer['username']} @{mentioned['username']}"}).raise_for_status()
        assert root in follows(d) and not follows(c)
        client.delete(path+f"/members/{newcomer['id']}",headers=a).raise_for_status()
        assert not follows(d)
        client.post(path+"/members",headers=a,json={"user_id":newcomer["id"]}).raise_for_status()
        assert not follows(d)
        send(b,f"Welcome @{newcomer['username']}",thread_root_id=root)
        assert root in follows(d) and not follows(x)
    finally:
        client.delete(path,headers=a).raise_for_status()


def test_thread_read_does_not_consume_timeline_or_other_followers(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, x = map(auth, (alice, bob, outsider))
    cid = client.post("/chats/group", headers=a, json={
        "name": "Separate read positions", "member_ids": [bob["id"]],
    }).raise_for_status().json()["id"]
    path = f"/chats/{cid}"

    def send(headers, content, **fields):
        return client.post(path+"/messages", headers=headers, json={"content": content, **fields}).raise_for_status().json()["id"]

    def chat(headers):
        return next(c for c in client.get("/chats/", headers=headers).raise_for_status().json()["chats"] if c["id"] == cid)

    def thread(headers):
        return client.get("/threads/following", headers=headers).raise_for_status().json()["threads"][0]

    try:
        root = send(a, "Root")
        client.post(path+"/read", headers=b, json={"message_id":root}).raise_for_status()
        reply1 = send(b, f"Reply first @{alice['username']}", thread_root_id=root)
        assert not client.get("/mentions/", headers=a).raise_for_status().json()["mentions"][0]["read"]
        assert thread(a)["unread_count"] == 1
        assert thread(b)["unread_count"] == 0
        assert not chat(a)["timeline_has_unread"]
        assert chat(a)["has_unread"]  # legacy clients still include replies
        timeline = send(b, "Unread main timeline")
        reply2 = send(b, "Reply second", thread_root_id=root)
        reader = path+f"/threads/{root}/read"
        assert client.post(reader, headers=x, json={"message_id":reply2}).status_code == 404
        assert client.post(reader, headers=a, json={"message_id":timeline}).status_code == 404
        assert client.post(reader, headers=a, json={"message_id":root}).status_code == 404
        assert thread(a)["unread_count"] == 2
        assert client.post(reader, headers=a, json={"message_id":reply2}).raise_for_status().json()["read_through"] == reply2
        assert client.post(reader, headers=a, json={"message_id":reply1}).raise_for_status().json()["read_through"] == reply2
        assert thread(a)["unread_count"] == 0
        assert client.get("/mentions/", headers=a).raise_for_status().json()["mentions"][0]["read"]
        assert thread(b)["unread_count"] == 0
        assert chat(a)["timeline_has_unread"]
        assert (chat(a)["read_through"] or 0) < timeline
        client.post(path+"/read", headers=a, json={"message_id":timeline}).raise_for_status()
        assert not chat(a)["timeline_has_unread"]
        assert thread(a)["read_through"] == reply2
        # A new reply is unread; deletion never rewinds the cursor.
        reply3 = send(b, "New reply", thread_root_id=root)
        assert thread(a)["unread_count"] == 1
        client.delete(path+f"/messages/{reply3}", headers=b).raise_for_status()
        assert thread(a)["unread_count"] == 0
        assert thread(a)["read_through"] == reply2
        client.patch(path+f"/threads/{root}/follow", headers=a, json={"following": False}).raise_for_status()
        unfollowed_read = client.post(reader, headers=a, json={"message_id":reply2}).raise_for_status().json()
        assert unfollowed_read == {"following": False, "read_through": reply2}
        reply4 = send(b, f"While unfollowed @{alice['username']}", thread_root_id=root)
        assert not client.get("/mentions/", headers=a).raise_for_status().json()["mentions"][0]["read"]
        assert client.post(reader, headers=a, json={"message_id":reply4}).raise_for_status().json() == {"following": False, "read_through": reply4}
        assert client.get("/mentions/", headers=a).raise_for_status().json()["mentions"][0]["read"]
        client.patch(path+f"/threads/{root}/follow", headers=a, json={"following": True}).raise_for_status()
        assert thread(a)["unread_count"] == 0
        assert thread(a)["read_through"] == reply4
    finally:
        client.delete(path, headers=a).raise_for_status()
