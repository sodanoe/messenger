"""Thread links share chat ACL, delivery positions and idempotent sends."""

import json
import uuid

from websockets.sync.client import connect

from tests.test_review_regressions import auth


def send(client, path, headers, content, **fields):
    return client.post(path + "/messages", headers=headers, json={"content": content, **fields}).raise_for_status().json()


def test_thread_history_membership_paging_delivery_and_deleted_root(client, make_user):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(owner), auth(peer), auth(outsider)
    cid = client.post("/chats/group", headers=a, json={"name":"Thread test", "member_ids":[peer["id"]]}).raise_for_status().json()["id"]
    other = client.post("/chats/group", headers=a, json={"name":"Another chat", "member_ids":[]}).raise_for_status().json()["id"]
    path, other_path = f"/chats/{cid}", f"/chats/{other}"
    try:
        root = send(client, path, a, "Thread root")
        mid = root["id"]
        assert "thread_root_id" not in root
        initial = client.get(path + "/messages?mark_read=false", headers=a).raise_for_status().json()["sync_cursor"]
        other_root = send(client, other_path, a, "Foreign root")["id"]
        key = str(uuid.uuid4())
        reply = send(client, path, b, "First thread reply", thread_root_id=mid, client_id=key)
        assert reply["thread_root_id"] == mid
        retry = send(client, path, b, "First thread reply", thread_root_id=mid, client_id=key)
        assert retry["deduplicated"] and retry["id"] == reply["id"]
        assert client.post(path + "/messages", headers=b, json={"content":"First thread reply","client_id":key}).status_code == 409
        assert client.post(path + "/messages", headers=b, json={"content":"Cross chat","thread_root_id":other_root}).status_code == 404
        assert client.post(path + "/messages", headers=b, json={"content":"Nested","thread_root_id":reply["id"]}).status_code == 400
        assert client.post(path + "/messages", headers=c, json={"content":"Forbidden","thread_root_id":mid}).status_code == 403
        second = send(client, path, a, "Second thread reply", thread_root_id=mid)
        legacy = client.get(path + "/messages?mark_read=false", headers=a).raise_for_status().json()["messages"]
        assert [m["id"] for m in legacy] == [second["id"], reply["id"], mid]
        timeline = client.get(path + "/messages?scope=timeline&mark_read=false", headers=a).raise_for_status().json()["messages"]
        assert [m["id"] for m in timeline] == [mid] and timeline[0]["thread_reply_count"] == 2
        delta = client.get(path + "/changes", headers=b, params={"after":initial}).raise_for_status().json()
        assert next(m for m in delta["messages"] if m["id"] == mid)["thread_reply_count"] == 2
        thread_path = path + f"/threads/{mid}/messages"
        page = client.get(thread_path, headers=b, params={"limit":1}).raise_for_status().json()
        assert page["root"]["id"] == mid and page["reply_count"] == 2
        assert page["messages"][0]["id"] == second["id"] and page["next_cursor"] == second["id"]
        last = client.get(thread_path, headers=b, params={"limit":1,"cursor":page["next_cursor"]}).raise_for_status().json()
        assert last["messages"][0]["id"] == reply["id"] and last["next_cursor"] is None
        assert client.get(thread_path, headers=c).status_code == 403
        assert client.get(path + "/threads/", headers=c).status_code == 403
        assert client.get(other_path + f"/threads/{mid}/messages", headers=a).status_code == 404
        assert client.get(path + f"/threads/{reply['id']}/messages", headers=b).status_code == 404
        client.delete(f"{path}/messages/{second['id']}", headers=a).raise_for_status()
        delta = client.get(path + "/changes", headers=b, params={"after":delta["sync_cursor"]}).raise_for_status().json()
        assert next(m for m in delta["messages"] if m["id"] == mid)["thread_reply_count"] == 1
        assert second["id"] in delta["deleted_ids"]
        client.delete(f"{path}/messages/{mid}", headers=a).raise_for_status()
        orphan = client.get(thread_path, headers=b).raise_for_status().json()
        assert orphan["root"] is None and orphan["messages"][0]["id"] == reply["id"]
        directory = client.get(path + "/threads/", headers=b).raise_for_status().json()["threads"]
        assert directory[0]["root_id"] == mid and directory[0]["root"] is None and directory[0]["reply_count"] == 1
        continued = send(client, path, b, "Thread survives deleted root", thread_root_id=mid)
        assert continued["thread_root_id"] == mid
    finally:
        client.delete(path, headers=a).raise_for_status()
        client.delete(other_path, headers=a).raise_for_status()


def test_thread_anchor_survives_account_deletion(client, make_user):
    owner, author = make_user(), make_user()
    a, b = auth(owner), auth(author)
    cid = client.post("/chats/group", headers=a, json={"name":"Thread anchor","member_ids":[author["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    try:
        root = send(client, path, b, "Root owned by author")["id"]
        survivor = send(client, path, a, "Reply by another user", thread_root_id=root)
        send(client, path, b, "Reply by deleted account", thread_root_id=root)
        before = client.get(path + "/messages?mark_read=false", headers=a).json()["sync_cursor"]
        client.delete("/users/me", headers=b).raise_for_status()
        page = client.get(f"{path}/threads/{root}/messages", headers=a).raise_for_status().json()
        assert page["root"] is None and page["reply_count"] == 1
        assert page["messages"][0]["id"] == survivor["id"]
        directory = client.get(path + "/threads/", headers=a).raise_for_status().json()["threads"]
        assert directory[0]["root_id"] == root and directory[0]["last_reply"]["id"] == survivor["id"]
        assert root in client.get(path + "/changes", headers=a, params={"after": before}).json()["deleted_ids"]
    finally:
        client.delete(path, headers=a).raise_for_status()


def test_thread_websocket_updates_and_restore_cursor(client, make_user):
    owner, peer = make_user(), make_user()
    a, b = auth(owner), auth(peer)
    cid = client.post("/chats/group",headers=a,json={"name":"Thread realtime","member_ids":[peer["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    try:
        # Connect first, so the new_message and thread_updated frames are live.
        ticket = client.post("/auth/ws/ticket", headers=b).raise_for_status().json()["ticket"]
        wsurl = str(client.base_url).rstrip("/").replace("http", "ws", 1) + "/ws?ticket=" + ticket
        with connect(wsurl, open_timeout=5) as ws:
            def until(kind, root=None):
                from app.schemas.ws import server_event_adapter
                for _ in range(10):
                    event = json.loads(ws.recv(timeout=5))
                    server_event_adapter.validate_python(event)
                    if event["type"] == kind and (root is None or event.get("root_id") == root):
                        return event
                raise AssertionError(kind)
            ws.send("ping:sync")
            until("pong")
            root = send(client, path, a, "Thread root")
            assert until("new_message")["id"] == root["id"]
            child = send(client, path, a, "Reply", thread_root_id=root["id"])
            event = until("new_message")
            assert event["id"] == child["id"] and event["thread_root_id"] == root["id"]
            update = until("thread_updated", root["id"])
            assert update["reply_count"] == 1 and update["change_version"] > event["change_version"]
            client.delete(f"{path}/messages/{child['id']}", headers=a).raise_for_status()
            assert until("message_deleted")["message_id"] == child["id"]
            assert until("thread_updated", root["id"])["reply_count"] == 0
    finally:
        client.delete(path, headers=a).raise_for_status()
