"""Personal DM visibility must never delete history or affect the peer."""
from uuid import uuid4

from tests.support.api import auth


def _chat(client, headers, chat_id):
    return next(c for c in client.get("/chats/", headers=headers).json()["chats"] if c["id"] == chat_id)


def test_close_reopen_is_personal_and_new_message_reopens_both(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(alice["token"]), auth(bob["token"]), auth(outsider["token"])
    client.post("/contacts", headers=a, json={"username": bob["username"]}).raise_for_status()
    chat = client.post("/chats/direct", headers=a, json={"user_id": bob["id"]}).json()["id"]
    path = f"/chats/{chat}/visibility"
    assert not _chat(client, a, chat)["hidden"]
    assert client.patch(path, json={"hidden": True}, headers=a).status_code == 204
    assert _chat(client, a, chat)["hidden"]
    assert not _chat(client, b, chat)["hidden"]
    assert client.patch(path, json={"hidden": False}, headers=c).status_code == 404
    assert client.patch(path, json={"hidden": False}, headers=a).status_code == 204
    assert not _chat(client, a, chat)["hidden"]

    # Real message resets visibility. Later idempotent retry leaves a newly
    # closed dialog closed. Both users can still read the original history.
    messages = f"/chats/{chat}/messages"
    original = {"content": "original retained", "client_id": str(uuid4())}
    mid = client.post(messages, json=original, headers=b).raise_for_status().json()["id"]
    for headers in (a, b):
        assert client.patch(path, json={"hidden": True}, headers=headers).status_code == 204
    assert client.post(messages, json=original, headers=b).raise_for_status().json()["id"] == mid
    for headers in (a, b):
        assert _chat(client, headers, chat)["hidden"]
        rows = client.get(messages + "?mark_read=false", headers=headers).raise_for_status().json()["messages"]
        assert any(row["id"] == mid and row["content"] == original["content"] for row in rows)
    client.post(messages, json={"content": "new message"}, headers=b).raise_for_status()
    for headers in (a, b):
        assert not _chat(client, headers, chat)["hidden"]
        rows = client.get(messages + "?mark_read=false", headers=headers).raise_for_status().json()["messages"]
        assert {row["content"] for row in rows} == {"original retained", "new message"}


def test_group_visibility_does_not_change_membership(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    group = client.post("/chats/group", headers=a, json={"name": "Visibility QA", "member_ids": [bob["id"]]}).raise_for_status().json()["id"]
    try:
        for headers in (a, b):
            assert client.patch(f"/chats/{group}/visibility", json={"hidden": True}, headers=headers).status_code == 400
            assert _chat(client, headers, group)["type"] == "group"
    finally:
        client.delete(f"/chats/{group}", headers=a).raise_for_status()


def test_close_dialog_after_peer_account_deleted(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    client.post("/contacts", headers=a, json={"username": bob["username"]}).raise_for_status()
    chat = client.post("/chats/direct", headers=a, json={"user_id": bob["id"]}).raise_for_status().json()["id"]
    client.post(f"/chats/{chat}/messages", headers=a, json={"content": "remaining history"}).raise_for_status()
    client.delete("/users/me", headers=b).raise_for_status()
    assert _chat(client, a, chat)["other_user_id"] is None
    assert client.patch(f"/chats/{chat}/visibility", json={"hidden": True}, headers=a).status_code == 204
    assert _chat(client, a, chat)["hidden"]
    rows = client.get(f"/chats/{chat}/messages?mark_read=false", headers=a).raise_for_status().json()["messages"]
    assert rows[0]["content"] == "remaining history"
