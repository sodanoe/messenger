"""Rich-v1 authorization, lossless editing, sync, projection and compatibility."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest

from app.schemas.ws import server_event_adapter
from tests.support.api import auth
from tests.support.realtime import open_device, until_event


def v1_base(base) -> str:
    value = str(base).rstrip("/")
    return value if value.endswith("/api/v1") else value + "/api/v1"


@pytest.fixture(scope="session")
def client(client):
    """The legacy server QA harness uses root BASE_URL; rich writes are v1 only."""
    with httpx.Client(base_url=v1_base(client.base_url), timeout=client.timeout, trust_env=False) as api:
        yield api


def paragraph(*runs):
    return {"type": "paragraph", "runs": list(runs)}


def run(text, *marks):
    return {"text": text, "marks": list(marks)}


def document(*blocks):
    return {"blocks": list(blocks)}


def payload(doc, **fields):
    return {"content_format": "rich-v1", "rich_content": doc, "client_id": str(uuid4()), **fields}


def edit(doc, revision):
    return {"content_format": "rich-v1", "rich_content": doc, "expected_content_revision": revision}


@pytest.fixture
def rich_group(client, make_user):
    capability = client.get("/capabilities").raise_for_status().json()
    assert capability["message_content_formats"] == ["markdown-v1", "rich-v1"]
    assert capability["rich_v1_write_enabled"] is True
    owner, peer, outsider = [make_user() for _ in range(3)]
    cid = client.post("/chats/group", headers=auth(owner), json={
        "name": "Rich integration", "member_ids": [peer["id"]],
    }).raise_for_status().json()["id"]
    try:
        yield f"/chats/{cid}", owner, peer, outsider
    finally:
        client.delete(f"/chats/{cid}", headers=auth(owner)).raise_for_status()


def exact_event(device, expected, *, message_id=None):
    """Allow control/presence frames, never overlook another message event."""
    for _ in range(12):
        event = json.loads(device.recv(timeout=4))
        server_event_adapter.validate_python(event)
        kind = event["type"]
        if kind == expected:
            if message_id is not None:
                key = "id" if kind == "new_message" else "message_id"
                assert event[key] == message_id, (kind, event[key], message_id)
            return event
        assert kind not in {"new_message", "message_edited"}, (
            "unexpected message event", kind, event.get("id", event.get("message_id")),
        )
    raise AssertionError(expected)


def test_rich_send_retry_style_cas_acl_sync_and_projection(client, rich_group, redis_client):
    path, owner, peer, outsider = rich_group
    a, b, x = map(auth, (owner, peer, outsider))
    url = path + "/messages"
    rich_url = url + "/rich"
    original = document(paragraph(run("a"), run("bc", {"type": "bold"}), run("d **literal** "),
                                  run("see", {"type": "link", "href": "https://hidden-rich.invalid"})))
    styled = document(paragraph(run("a"), run("bc", {"type": "italic"}), run("d **literal** "),
                                run("see", {"type": "link", "href": "https://hidden-rich.invalid"})))
    body = payload(original)
    assert client.post(rich_url, json=body).status_code == 401
    assert client.post(rich_url, headers=x, json=body).status_code == 403
    pending_key = f"ws:pending:{peer['id']}"
    assert not redis_client.exists(f"ws:online:{peer['id']}", pending_key)
    with httpx.Client(base_url=v1_base(os.getenv("SECOND_BASE_URL") or client.base_url), timeout=10) as other:
        # The receiver worker's subscriber must finish the old live event
        # while the peer is still offline. A following owner-only read event
        # is a real Pub/Sub barrier on that same worker, not a timing sleep.
        with open_device(other, a) as witness:
            witness.send("ping:sync")
            exact_event(witness, "pong")
            old = client.post(url, headers=a, json={"content": "**Markdown stays**"}).raise_for_status().json()
            assert "content_format" not in old and "rich_content" not in old
            live = exact_event(witness, "new_message", message_id=old["id"])
            assert not live.get("replay") and live["content"] == old["content"]
            client.post(path + "/read", headers=a, json={"message_id": old["id"]}).raise_for_status()
            exact_event(witness, "chat_read", message_id=old["id"])
        assert redis_client.lrange(pending_key, 0, -1) == [str(old["id"])]
        cursor = client.get(url, headers=b, params={"mark_read": False}).raise_for_status().json()["sync_cursor"]
        with open_device(other, b) as device:
            # accept() precedes offline drain. Consume and prove the prior
            # Markdown replay explicitly before testing a new live rich frame.
            replay = exact_event(device, "new_message", message_id=old["id"])
            assert replay["replay"] and replay["content"] == old["content"]
            assert "content_format" not in replay and "rich_content" not in replay and "content_revision" not in replay
            device.send("ping:sync")
            exact_event(device, "pong")
            assert not redis_client.exists(pending_key)
            sent = client.post(rich_url, headers=a, json=body).raise_for_status().json()
            mid, revision = sent["id"], sent["content_revision"]
            assert sent["rich_content"] == original and sent["content"] == "abcd **literal** see"
            assert sent["rich_mentions"] == []
            event = exact_event(device, "new_message", message_id=mid)
            assert not event.get("replay") and event["rich_content"] == original and event["content_revision"] == revision
            assert event["change_version"] == sent["change_version"]
            assert client.post(rich_url, headers=a, json=body).raise_for_status().json()["deduplicated"]
            assert other.post(rich_url, headers=a, json={**body, "rich_content": styled}).status_code == 409
            assert client.post(url, headers=a, json={"content": sent["content"], "client_id": body["client_id"]}).status_code == 409
            assert client.put(f"{url}/{mid}", headers=a, json={"new_content": sent["content"]}).status_code == 409
            assert client.put(f"{url}/{old['id']}/rich", headers=a, json=edit(original, revision)).status_code == 409
            for actor in (b, x):
                assert client.put(f"{url}/{mid}/rich", headers=actor, json=edit(styled, revision)).status_code == 403
            client.post(f"{url}/{mid}/reactions", headers=b, json={"emoji": "👍"}).raise_for_status()
            updated = other.put(f"{url}/{mid}/rich", headers=a, json=edit(styled, revision)).raise_for_status().json()
            assert updated["content"] == sent["content"] and updated["rich_content"] == styled
            assert updated["content_revision"] != revision and updated["change_version"] > sent["change_version"]
            event = exact_event(device, "message_edited", message_id=mid)
            assert event["rich_content"] == styled and event["content_revision"] == updated["content_revision"]
            assert event["change_version"] == updated["change_version"]
            assert client.put(f"{url}/{mid}/rich", headers=a, json=edit(original, revision)).status_code == 409
            assert client.post(rich_url, headers=a, json=body).status_code == 409
            device.send("ping:sync")
            exact_event(device, "pong")
    history = client.get(url, headers=b, params={"mark_read": False}).raise_for_status().json()["messages"]
    assert history[0]["rich_content"] == styled and history[0]["content_revision"] == updated["content_revision"]
    assert "content_format" not in history[1] and history[1]["content"] == "**Markdown stays**"
    assert client.get(url, headers=x).status_code == 403
    changes = client.get(path + "/changes", params={"after": cursor}, headers=b).raise_for_status().json()
    assert changes["messages"][0]["rich_content"] == styled
    assert client.get(path + "/changes?after=0", headers=x).status_code == 403

    # Reply previews are plain and marked rich, never a nested doc or CAS.
    reply = client.post(rich_url, headers=b, json=payload(document(paragraph(run("reply"))),
                        reply_to_id=mid, thread_root_id=mid)).raise_for_status().json()
    assert reply["reply_to"]["content"] == sent["content"] and reply["reply_to"]["content_format"] == "rich-v1"
    assert "rich_content" not in reply["reply_to"] and "content_revision" not in reply["reply_to"]
    thread = client.get(path + f"/threads/{mid}/messages", headers=a).raise_for_status().json()
    assert thread["root"]["rich_content"] == styled and thread["messages"][0]["rich_content"] == reply["rich_content"]
    assert client.get(path + "/threads/", headers=b).raise_for_status().json()["threads"][0]["root"]["rich_content"] == styled
    results = client.post("/search/messages", headers=b, json={"q": "abcd", "chat_id": sent["chat_id"]}).raise_for_status().json()["results"]
    assert [item["message_id"] for item in results] == [mid]
    hidden = client.post("/search/messages", headers=b, json={"q": "hidden-rich.invalid", "chat_id": sent["chat_id"]}).raise_for_status().json()
    assert not hidden["results"]
    client.patch(f"{url}/{mid}/saved", headers=b, json={"saved": True}).raise_for_status()
    assert client.get("/saved/", headers=b).raise_for_status().json()["messages"][0]["message_id"] == mid
    client.delete(f"{url}/{mid}", headers=a).raise_for_status()
    assert client.post(rich_url, headers=a, json=body).status_code == 410


def test_rich_mentions_and_group_visibility(client, rich_group):
    path, owner, peer, outsider = rich_group
    a, b, x = map(auth, (owner, peer, outsider))
    token = "@" + peer["username"]
    doc = document(paragraph(run("😀 " + token[:4]), run(token[4:], {"type": "bold"}),
                             run(" @" + outsider["username"] + " "),
                             run(token, {"type": "code"}), run(" "),
                             run(token, {"type": "link", "href": "https://example.invalid"})),
                   {"type": "code_block", "text": "@channel " + token})
    body = payload(doc)
    sent = client.post(path + "/messages/rich", headers=a, json=body).raise_for_status().json()
    assert sent["mentions"] == [{"user_id": peer["id"], "username": peer["username"]}]
    assert sent["rich_mentions"] == [{"block": 0, "item": None, "start": 2, "end": 2 + len(token),
                                     "kind": "user", "username": peer["username"], "user_id": peer["id"]}]
    assert "group_mention" not in sent
    assert [item["message_id"] for item in client.get("/mentions/", headers=b).raise_for_status().json()["mentions"]] == [sent["id"]]
    assert client.get("/mentions/", headers=x).raise_for_status().json()["mentions"] == []
    group_doc = document(paragraph(run("@channel", {"type": "bold"})))
    assert client.post(path + "/messages/rich", headers=b, json=payload(group_doc)).status_code == 403
    assert client.put(path + f"/messages/{sent['id']}/rich", headers=a,
                      json=edit(group_doc, sent["content_revision"])).status_code == 400
    group_message = client.post(path + "/messages/rich", headers=a, json=payload(group_doc)).raise_for_status().json()
    assert group_message["group_mention"] == "channel"
    assert group_message["rich_mentions"] == [{"block": 0, "item": None, "start": 0, "end": 8,
                                             "kind": "group", "username": "channel", "group": "channel"}]
    suppressed = document(paragraph(run("@channel", {"type": "code"})))
    revised = client.put(path + f"/messages/{group_message['id']}/rich", headers=a,
                         json=edit(suppressed, group_message["content_revision"])).raise_for_status().json()
    assert revised["group_mention"] is None and revised["rich_mentions"] == []


def test_rich_cross_worker_retry_and_cas(client, rich_group):
    path, owner, peer, _ = rich_group
    a, b = auth(owner), auth(peer)
    url = path + "/messages/rich"
    original = document(paragraph(run("race", {"type": "bold"})))
    request = payload(original)
    with httpx.Client(base_url=v1_base(os.getenv("SECOND_BASE_URL") or client.base_url), timeout=10) as other:
        with ThreadPoolExecutor(4) as pool:
            futures = [pool.submit(api.post, url, headers=a, json=request) for api in (client, other, client, other)]
            replies = [future.result().raise_for_status().json() for future in futures]
        assert len({item["id"] for item in replies}) == 1
        assert sum(item.get("deduplicated", False) for item in replies) == 3
        sent = replies[0]
        edit_url = path + f"/messages/{sent['id']}/rich"
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(api.put, edit_url, headers=a, json=edit(document(paragraph(run("race", {"type": mark}))),
                       sent["content_revision"])) for api, mark in ((client, "italic"), (other, "strike"))]
            statuses = sorted(future.result().status_code for future in futures)
        assert statuses == [200, 409]
        history = client.get(path + "/messages", headers=b, params={"mark_read": False}).raise_for_status().json()["messages"]
        assert len(history) == 1 and history[0]["content_revision"] != sent["content_revision"]


def test_rich_direct_and_attachment_owner(client, make_user):
    owner, peer, outsider = [make_user() for _ in range(3)]
    a, b, x = map(auth, (owner, peer, outsider))
    empty = document(paragraph())
    file = client.post("/media/files", headers=a, files={"file": ("rich-example.txt", b"fixture", "text/plain")}).raise_for_status().json()
    foreign = client.post("/media/files", headers=x, files={"file": ("foreign.txt", b"foreign", "text/plain")}).raise_for_status().json()
    direct = "/chats/direct/messages/rich"
    assert client.post(direct, headers=a, json=payload(empty, user_id=peer["id"], media_id=foreign["id"])).status_code == 404
    assert client.post(direct, headers=a, json=payload(empty, user_id=peer["id"])).status_code == 422
    sent = client.post(direct, headers=a, json=payload(empty, user_id=peer["id"], media_id=file["id"])).raise_for_status().json()
    assert sent["content"] == "" and sent["rich_content"] == empty and sent["attachment"]["name"] == "rich-example.txt"
    path = f"/chats/{sent['chat_id']}/messages"
    assert client.get(path, headers=b).raise_for_status().json()["messages"][0]["rich_content"] == empty
    # Blocked contact cannot write via the new path.
    client.post(f"/users/{owner['id']}/block", headers=b).raise_for_status()
    assert client.post(path + "/rich", headers=a, json=payload(document(paragraph(run("blocked"))))).status_code == 403


def test_rich_offline_replay_exact(client, rich_group, redis_client):
    path, owner, peer, _ = rich_group
    a, b = auth(owner), auth(peer)
    doc = document(paragraph(run("offline", {"type": "bold"})))
    redis_client.delete(f"ws:online:{peer['id']}", f"ws:pending:{peer['id']}")
    sent = client.post(path + "/messages/rich", headers=a, json=payload(doc)).raise_for_status().json()
    with open_device(client, b) as device:
        event = until_event(device, "new_message")
        assert event["replay"] and event["id"] == sent["id"] and event["rich_content"] == doc
        assert event["content_revision"] == sent["content_revision"]
