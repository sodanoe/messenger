"""First sends create the relationship and message together, not a phantom DM."""
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx

from tests.support.api import auth


def _direct(client, headers):
    return [c for c in client.get("/chats/", headers=headers).raise_for_status().json()["chats"] if c["type"] == "direct"]


def test_first_send_is_atomic_and_idempotent(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    path = "/chats/direct/messages"
    assert client.post(path, headers=a, json={"user_id": bob["id"], "client_id": str(uuid4())}).status_code == 422
    assert client.post(path, headers=a, json={"user_id": bob["id"], "media_id": 2147483647, "client_id": str(uuid4())}).status_code == 404
    for headers in (a, b):
        assert _direct(client, headers) == []
        assert client.get("/contacts", headers=headers).json() == []
    request = {"user_id": bob["id"], "content": "first atomic message", "client_id": str(uuid4())}
    second = os.environ.get("SECOND_BASE_URL", str(client.base_url)).rstrip("/")
    def send(base):
        return httpx.post(base + path, headers=a, json=request, timeout=15).raise_for_status().json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, retry = list(pool.map(send, [str(client.base_url).rstrip("/"), second]))
    assert first["id"] == retry["id"] and first["chat_id"] == retry["chat_id"]
    assert bool(first.get("deduplicated")) != bool(retry.get("deduplicated"))
    chat_id = first["chat_id"]
    for headers in (a, b):
        assert [c["id"] for c in _direct(client, headers)] == [chat_id]
        rows = client.get(f"/chats/{chat_id}/messages?mark_read=false", headers=headers).raise_for_status().json()["messages"]
        assert [row["content"] for row in rows] == [request["content"]]


def test_simultaneous_first_sends_share_dialog(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    base = str(client.base_url).rstrip("/")
    another = os.environ.get("SECOND_BASE_URL", base).rstrip("/")
    def send(args):
        endpoint, headers, recipient, content = args
        return httpx.post(endpoint + "/chats/direct/messages", headers=headers,
                          json={"user_id": recipient, "client_id": str(uuid4()), "content": content},
                          timeout=15).raise_for_status().json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(send, [(base, a, bob["id"], "one"), (another, b, alice["id"], "two")]))
    assert first["chat_id"] == second["chat_id"] and first["id"] != second["id"]
    for headers in (a, b):
        assert [c["id"] for c in _direct(client, headers)] == [first["chat_id"]]
        rows = client.get(f"/chats/{first['chat_id']}/messages?mark_read=false", headers=headers).json()["messages"]
        assert {row["content"] for row in rows} == {"one", "two"}


def test_first_send_preserves_block_and_reuses_legacy_empty_dialog(client, make_user):
    alice, bob = make_user(), make_user()
    a, b = auth(alice["token"]), auth(bob["token"])
    path = "/chats/direct/messages"
    assert client.post(path, headers=a, json={"user_id": alice["id"], "content": "self", "client_id": str(uuid4())}).status_code == 400
    client.post("/contacts", headers=a, json={"username": bob["username"]}).raise_for_status()
    client.post(f"/contacts/{alice['id']}/block", headers=b).raise_for_status()
    request = {"user_id": bob["id"], "content": "not allowed", "client_id": str(uuid4())}
    assert client.post(path, headers=a, json=request).status_code == 403
    assert _direct(client, a) == [] and _direct(client, b) == []
    client.post(f"/contacts/{alice['id']}/unblock", headers=b).raise_for_status()
    old = client.post("/chats/direct", headers=a, json={"user_id": bob["id"]}).raise_for_status().json()["id"]
    client.delete(f"/contacts/{bob['id']}", headers=a).raise_for_status()
    result = client.post(path, headers=a, json=request).raise_for_status().json()
    assert result["chat_id"] == old
    assert [c["id"] for c in _direct(client, a)] == [old]
