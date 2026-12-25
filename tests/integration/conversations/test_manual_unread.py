"""Personal unread markers cannot roll back reads or be cleared by stale devices."""
from concurrent.futures import ThreadPoolExecutor
import os

import httpx
import pytest

from tests.support.api import auth


def chat(client, headers, cid):
    return next(row for row in client.get("/chats/", headers=headers).raise_for_status().json()["chats"] if row["id"] == cid)


@pytest.mark.parametrize("direct", [True, False])
def test_manual_unread_independent_and_generation_safe(client, make_user, direct):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(alice["token"]), auth(bob["token"]), auth(outsider["token"])
    if direct:
        client.post("/contacts", headers=a, json={"username": bob["username"]}).raise_for_status()
        cid = client.post("/chats/direct", headers=a, json={"user_id": bob["id"]}).raise_for_status().json()["id"]
    else:
        cid = client.post("/chats/group", headers=a, json={"name": "Manual unread", "member_ids": [bob["id"]]}).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    def mark(headers, value=True):
        return client.patch(path + "/unread", headers=headers, json={"unread": value}).raise_for_status().json()["manual_unread_token"]

    def read(headers, mid, **kwargs):
        return client.post(path + "/read", headers=headers, json={"message_id": mid, **kwargs}).raise_for_status().json()

    try:
        assert client.patch(path + "/unread", headers=a, json={"unread": True}).status_code == 409
        assert client.patch(path + "/unread", headers=c, json={"unread": True}).status_code == 404
        first = client.post(path + "/messages", headers=b, json={"content": "Read once"}).raise_for_status().json()["id"]
        second = client.post(path + "/messages", headers=b, json={"content": "Read twice"}).raise_for_status().json()["id"]
        assert read(a, second)["read_through"] == second
        assert chat(client, a, cid)["has_unread"] is False
        peer_before = chat(client, b, cid)
        token1 = mark(a)
        assert chat(client, a, cid)["has_unread"]
        assert chat(client, a, cid)["read_through"] == second
        assert chat(client, b, cid)["manual_unread_token"] is None
        peer_after = chat(client, b, cid)
        assert peer_before.get("peer_read_through") == peer_after.get("peer_read_through")
        assert peer_before["has_unread"] == peer_after["has_unread"]
        assert peer_before["read_through"] == peer_after["read_through"]
        client.get(path + "/messages?mark_read=false", headers=a).raise_for_status()
        assert chat(client, a, cid)["manual_unread_token"] == token1
        token2 = mark(a)
        assert token1 != token2
        # A device already viewing the chat sends null, and an older opening
        # can only acknowledge its own token. Neither clears the new mark.
        for marker in (None, token1):
            receipt = read(a, first, manual_unread_token=marker)
            assert receipt["read_through"] == second
            assert receipt["manual_unread_token"] == token2
            assert receipt["has_unread"]
        receipt = read(a, second, manual_unread_token=token2)
        assert receipt["manual_unread_token"] is None and not receipt["has_unread"]
        assert receipt["read_through"] == second
        # Clearing the manual flag is not an implicit read of unseen traffic.
        mark(a)
        third = client.post(path + "/messages", headers=b, json={"content": "New incoming"}).raise_for_status().json()["id"]
        assert mark(a, False) is None
        assert chat(client, a, cid)["has_unread"] and chat(client, a, cid)["read_through"] == second
        assert read(a, third)["read_through"] == third
        mark(a)
        # Legacy explicit read still works; a peek does not.
        client.get(path + "/messages", headers=a).raise_for_status()
        assert not chat(client, a, cid)["has_unread"]
        mark(a)

        # A stale receipt and a new mark race across independent workers; the
        # most recent marker survives regardless of which lock is won first.
        previous = chat(client, a, cid)["manual_unread_token"]
        base = str(client.base_url).rstrip("/")
        other = os.environ.get("SECOND_BASE_URL", base).rstrip("/")
        with ThreadPoolExecutor(max_workers=2) as pool:
            mark_result = pool.submit(httpx.patch, base + path + "/unread", headers=a, json={"unread": True}, timeout=15)
            read_result = pool.submit(httpx.post, other + path + "/read", headers=a, json={"message_id": third, "manual_unread_token": previous}, timeout=15)
            newest = mark_result.result().raise_for_status().json()["manual_unread_token"]
            read_result.result().raise_for_status()
        assert chat(client, a, cid)["manual_unread_token"] == newest
        assert chat(client, a, cid)["read_through"] == third
        assert newest != previous
        # If all marked history is deleted, the old marker must not resurface
        # in a completely new conversation, including after a legacy peek.
        for mid in (first, second, third):
            client.delete(path + f"/messages/{mid}", headers=b).raise_for_status()
        assert chat(client, a, cid)["manual_unread_token"] is None
        new_message = client.post(path + "/messages", headers=b, json={"content": "Fresh history"}).raise_for_status().json()["id"]
        assert chat(client, a, cid)["manual_unread_token"] is None
        assert read(a, new_message, manual_unread_token=None)["has_unread"] is False
    finally:
        client.delete(path, headers=a).raise_for_status()
