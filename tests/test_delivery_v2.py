"""Regression cases for read state and delayed or concurrent delivery."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.test_review_regressions import auth


@pytest.fixture(params=["direct", "group"])
def conversation(request, client, make_user):
    sender, reader = make_user(), make_user()
    if request.param == "direct":
        client.post(
            "/contacts", json={"username": reader["username"]}, headers=auth(sender)
        ).raise_for_status()
        body = {"user_id": reader["id"]}
    else:
        body = {"name": "Read state", "member_ids": [reader["id"]]}
    chat_id = (
        client.post("/chats/" + request.param, json=body, headers=auth(sender))
        .raise_for_status()
        .json()["id"]
    )
    try:
        yield chat_id, auth(sender), auth(reader)
    finally:
        client.delete(f"/chats/{chat_id}", headers=auth(sender)).raise_for_status()


def _chat(client, reader, cid):
    return next(
        c
        for c in client.get("/chats/", headers=reader).json()["chats"]
        if c["id"] == cid
    )


def test_preview_is_not_a_read_receipt(client, conversation):
    cid, sender, reader = conversation
    base = f"/chats/{cid}"

    def send(text):
        return (
            client.post(base + "/messages", json={"content": text}, headers=sender)
            .raise_for_status()
            .json()["id"]
        )

    first = send("first")
    assert _chat(client, reader, cid)["has_unread"]
    client.get(base + "/messages?mark_read=false", headers=reader).raise_for_status()
    assert _chat(client, reader, cid)["has_unread"]
    last = send("second")
    receipt = (
        client.post(base + "/read", headers=reader, json={"message_id": first})
        .raise_for_status()
        .json()
    )
    assert receipt["has_unread"] and _chat(client, reader, cid)["has_unread"]
    receipt = (
        client.post(base + "/read", headers=reader, json={"message_id": last})
        .raise_for_status()
        .json()
    )
    assert not receipt["has_unread"]
    assert not _chat(client, reader, cid)["has_unread"]
    client.post(
        base + "/read", headers=reader, json={"message_id": first}
    ).raise_for_status()
    assert not _chat(client, reader, cid)["has_unread"]
    state = _chat(client, reader, cid)
    assert state["read_through"] == last
    if state["type"] == "direct":
        assert _chat(client, sender, cid)["peer_read_through"] == last
    send("third")
    client.get(base + "/messages", headers=reader).raise_for_status()
    assert not _chat(client, reader, cid)["has_unread"]


def test_read_receipt_bound_to_chat(client, make_user, conversation):
    cid, sender, reader = conversation
    base = f"/chats/{cid}"
    mid = client.post(
        base + "/messages", json={"content": "hi"}, headers=sender
    ).json()["id"]
    response = client.post(
        base + "/read", headers=auth(make_user()), json={"message_id": mid}
    )
    assert response.status_code == 403
    response = client.post(
        base + "/read", headers=reader, json={"message_id": mid + 1000}
    )
    assert response.status_code == 404
    assert _chat(client, reader, cid)["has_unread"]


def test_history_and_chat_preview_have_same_order(client, conversation):
    cid, sender, reader = conversation
    url = f"/chats/{cid}/messages"

    def send(i):
        return (
            client.post(url, headers=sender, json={"content": f"batch {i}"})
            .raise_for_status()
            .json()
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        sent = list(pool.map(send, range(12)))
    history = client.get(url, headers=reader).json()["messages"]
    assert [m["id"] for m in history] == sorted((m["id"] for m in sent), reverse=True)
    chat = _chat(client, reader, cid)
    assert chat["last_message"] == history[0]["content"]
    assert chat["last_message_id"] == history[0]["id"]


def test_read_on_one_device_updates_another(client, conversation):
    from websockets.sync.client import connect

    cid, sender, reader = conversation
    base = f"/chats/{cid}"
    ticket = client.post("/auth/ws/ticket", headers=reader).json()["ticket"]
    url = (
        str(client.base_url).rstrip("/").replace("http", "ws", 1)
        + "/ws?ticket="
        + ticket
    )
    with connect(url) as device:
        sent = client.post(
            base + "/messages", json={"content": "hello"}, headers=sender
        ).json()
        client.post(
            base + "/read", headers=reader, json={"message_id": sent["id"]}
        ).raise_for_status()
        for _ in range(5):
            event = json.loads(device.recv(timeout=3))
            if event["type"] == "chat_read":
                assert event["chat_id"] == cid and event["message_id"] == sent["id"]
                return
        pytest.fail("No read receipt")


def test_sending_a_reply_does_not_ack_unseen_messages(client, conversation):
    cid, sender, reader = conversation
    base = f"/chats/{cid}"
    client.post(
        base + "/messages", headers=sender, json={"content": "first"}
    ).raise_for_status()
    last = (
        client.post(
            base + "/messages", headers=reader, json={"content": "from my other tab"}
        )
        .raise_for_status()
        .json()
    )
    assert _chat(client, reader, cid)["has_unread"]
    client.post(
        base + "/read", headers=reader, json={"message_id": last["id"]}
    ).raise_for_status()
    assert not _chat(client, reader, cid)["has_unread"]


def test_deleted_only_incoming_is_no_longer_unread(client, conversation):
    cid, sender, reader = conversation
    url = f"/chats/{cid}/messages"
    mid = (
        client.post(url, headers=sender, json={"content": "remove"})
        .raise_for_status()
        .json()["id"]
    )
    client.delete(f"{url}/{mid}", headers=sender).raise_for_status()
    assert not _chat(client, reader, cid)["has_unread"]
