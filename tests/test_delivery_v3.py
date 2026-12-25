"""Integration with local API. SECOND_BASE_URL selects another API process."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from tests.test_review_regressions import auth


@pytest.fixture
def group(client, make_user):
    author, peer = make_user(), make_user()
    cid = (
        client.post(
            "/chats/group",
            json={"name": "Test changes", "member_ids": [peer["id"]]},
            headers=auth(author),
        )
        .raise_for_status()
        .json()["id"]
    )
    try:
        yield f"/chats/{cid}", auth(author), auth(peer)
    finally:
        client.delete(f"/chats/{cid}", headers=auth(author)).raise_for_status()


def test_parallel_retry_after_lost_response(client, group):
    path, a, b = group
    url = path + "/messages"
    request = {"client_id": str(uuid.uuid4()), "content": "Same request"}
    with httpx.Client(
        base_url=os.getenv("SECOND_BASE_URL") or str(client.base_url)
    ) as other:

        def send(i):
            return (
                (other if i % 2 else client)
                .post(url, headers=a, json=request)
                .raise_for_status()
                .json()
            )

        with ThreadPoolExecutor(6) as pool:
            result = list(pool.map(send, range(12)))
    assert len(set(m["id"] for m in result)) == 1
    assert sum(m.get("deduplicated", False) for m in result) == 11
    history = client.get(url, headers=b).json()
    assert len(history["messages"]) == 1
    assert (
        client.post(
            url, headers=a, json={**request, "content": "Different"}
        ).status_code
        == 409
    )
    assert client.post(url, headers=a, json=request).json()["deduplicated"]
    assert (
        client.get(
            path + "/changes", params={"after": history["sync_cursor"]}, headers=b
        ).json()["messages"]
        == []
    )
    assert client.post(url, headers=b, json=request).json()["id"] != result[0]["id"]
    client.delete(url + "/" + str(result[0]["id"]), headers=a).raise_for_status()
    assert client.post(url, headers=a, json=request).status_code == 410
    # The 410 response must release the conversation write lock immediately.
    # Confirm history and another write from a separate API process.
    with httpx.Client(base_url=os.getenv("SECOND_BASE_URL") or str(client.base_url), timeout=10) as other:
        for _ in range(3):
            assert client.post(url, headers=a, json=request).status_code == 410
            assert len(other.get(url, headers=b).raise_for_status().json()["messages"]) == 1
        other.post(url, headers=b, json={"content": "After deleted replay"}).raise_for_status()


def test_recover_offline_edits_deletes_reactions_and_backlog(client, group, make_user):
    path, a, b = group
    url = path + "/messages"

    def send(text):
        return (
            client.post(url, headers=a, json={"content": text})
            .raise_for_status()
            .json()["id"]
        )

    first, second, third = [send(x) for x in ["before", "remove", "react"]]
    position = client.get(url, headers=b).json()["sync_cursor"]
    client.put(
        f"{url}/{first}", headers=a, json={"new_content": "edited"}
    ).raise_for_status()
    client.delete(f"{url}/{second}", headers=a).raise_for_status()
    client.post(
        f"{url}/{third}/reactions", headers=a, json={"emoji": "👍"}
    ).raise_for_status()
    backlog = {send(f"offline{i}") for i in range(108)}

    def page(since, until=None):
        params = {"after": since}
        if until is not None:
            params["through"] = until
        return (
            client.get(path + "/changes", headers=b, params=params)
            .raise_for_status()
            .json()
        )

    current = page(position)
    assert current["has_more"]
    assert current["deleted_ids"] == [second]
    end = current["through"]
    late = send("at the same time")
    restored = []
    while True:
        restored.extend(current["messages"])
        assert current["sync_cursor"] > position
        position = current["sync_cursor"]
        if not current["has_more"]:
            break
        current = page(position, end)
    items = {m["id"]: m for m in restored}
    assert len(items) == len(restored) and set(items) == backlog | {first, third}
    assert items[first]["content"] == "edited"
    assert items[third]["reactions"][0]["emoji"] == "👍"
    assert [m["id"] for m in page(position)["messages"]] == [late]
    assert (
        client.get(path + "/changes?after=0", headers=auth(make_user())).status_code
        == 403
    )
    assert client.get(path + "/changes?after=-1", headers=b).status_code == 422
    assert (
        client.get(path + "/changes?after=999999999999", headers=b).status_code == 409
    )


def test_deleted_account_changes(client, group):
    path, a, b = group
    url = path + "/messages"
    first = client.post(url, headers=a, json={"content": "stay"}).json()["id"]
    other = client.post(url, headers=b, json={"content": "gone"}).json()["id"]
    client.post(
        f"{url}/{first}/reactions", headers=b, json={"emoji": "👍"}
    ).raise_for_status()
    pos = client.get(url, headers=a).json()["sync_cursor"]
    client.delete("/users/me", headers=b).raise_for_status()
    restored = (
        client.get(path + f"/changes?after={pos}", headers=a).raise_for_status().json()
    )
    assert restored["deleted_ids"] == [other]
    assert [(m["id"], m["reactions"]) for m in restored["messages"]] == [(first, [])]


def test_direct_attachment_retry_is_scoped_to_chat(client, make_user):
    from tests.test_review_regressions import _upload

    author, contact = make_user(), make_user()
    headers = auth(author)
    client.post(
        "/contacts", json={"username": contact["username"]}, headers=headers
    ).raise_for_status()
    direct = (
        client.post("/chats/direct", json={"user_id": contact["id"]}, headers=headers)
        .raise_for_status()
        .json()["id"]
    )
    other = (
        client.post(
            "/chats/group", json={"name": "same key", "member_ids": []}, headers=headers
        )
        .raise_for_status()
        .json()["id"]
    )
    url = f"/chats/{direct}/messages"
    try:
        upload = _upload(client, headers)
        original = (
            client.post(url, headers=headers, json={"content": "quote"})
            .raise_for_status()
            .json()
        )
        body = {
            "client_id": str(uuid.uuid4()),
            "media_id": upload["id"],
            "reply_to_id": original["id"],
        }
        sent = client.post(url, headers=headers, json=body).raise_for_status().json()
        client.post(
            f"{url}/{sent['id']}/reactions", headers=auth(contact), json={"emoji": "👍"}
        ).raise_for_status()
        repeated = (
            client.post(url, headers=headers, json=body).raise_for_status().json()
        )
        assert repeated["id"] == sent["id"] and repeated["media_url"] == upload["url"]
        assert (
            repeated["reply_to"] == sent["reply_to"]
            and repeated["reactions"][0]["emoji"] == "👍"
        )
        assert (
            client.post(
                url, headers=headers, json={**body, "reply_to_id": None}
            ).status_code
            == 409
        )
        assert (
            client.post(
                url, headers=headers, json={**body, "client_id": "invalid"}
            ).status_code
            == 422
        )
        new = (
            client.post(
                f"/chats/{other}/messages",
                headers=headers,
                json={"content": "ok", "client_id": body["client_id"]},
            )
            .raise_for_status()
            .json()
        )
        assert new["id"] != sent["id"]
    finally:
        for cid in (direct, other):
            client.delete(f"/chats/{cid}", headers=headers).raise_for_status()


def test_heartbeat_and_no_double_notification(client, group):
    import json

    from websockets.sync.client import connect

    path, sender, peer = group
    ticket = (
        client.post("/auth/ws/ticket", headers=peer).raise_for_status().json()["ticket"]
    )
    url = (
        str(client.base_url).rstrip("/").replace("http", "ws", 1)
        + "/ws?ticket="
        + ticket
    )
    body = {"content": "exactly one event", "client_id": str(uuid.uuid4())}
    with connect(url) as device:
        device.send("ping:sync")
        for _ in range(5):
            if json.loads(device.recv(timeout=4))["type"] == "pong":
                break
        else:
            pytest.fail("No heartbeat acknowledgement")
        for _ in range(2):
            client.post(
                path + "/messages", headers=sender, json=body
            ).raise_for_status()
        client.post(
            path + "/messages", headers=sender, json={"content": "sentinel"}
        ).raise_for_status()
        received = []
        for _ in range(6):
            event = json.loads(device.recv(timeout=4))
            if event["type"] == "new_message":
                received.append(event["content"])
                if event["content"] == "sentinel":
                    break
        assert received == ["exactly one event", "sentinel"]


def test_cursor_limits_preserve_order_and_change_window(client, group):
    from tests.test_media import make_jpeg_bytes

    path, a, b = group
    url = path + "/messages"
    media = client.post(
        "/media/upload", headers=a,
        files={"file": ("page.jpg", make_jpeg_bytes(), "image/jpeg")},
    ).raise_for_status().json()["id"]
    ids = [client.post(url, headers=a, json={"content": str(i), "media_id": media})
           .raise_for_status().json()["id"] for i in range(5)]
    for suffix, key in (("/messages", "messages"), ("/media", "media")):
        params = {"limit": 2, "mark_read": False}
        seen = []
        counts = []
        while True:
            page = client.get(path + suffix, headers=b, params=params).raise_for_status().json()
            counts.append(len(page[key]))
            seen.extend(item["id"] for item in page[key])
            if page["next_cursor"] is None:
                break
            params["cursor"] = page["next_cursor"]
            assert len(counts) < 4
        assert counts == [2, 2, 1]
        assert seen == ids[::-1]
        for invalid in (0, 101):
            assert client.get(path + suffix, headers=b, params={"limit": invalid}).status_code == 422

    client.delete(f"{url}/{ids[0]}", headers=a).raise_for_status()
    params = {"after": 0, "limit": 2}
    seen, deleted, counts = [], [], []
    while True:
        page = client.get(path + "/changes", headers=b, params=params).raise_for_status().json()
        seen.extend(item["id"] for item in page["messages"])
        deleted.extend(page["deleted_ids"])
        counts.append(len(page["messages"]) + len(page["deleted_ids"]))
        if not page["has_more"]:
            break
        params.update(after=page["sync_cursor"], through=page["through"])
        assert len(counts) < 4
    assert counts == [2, 2, 1]
    assert sorted(seen) == ids[1:]
    assert deleted == ids[:1]
    assert page["sync_cursor"] == page["through"]
    assert client.get(path + "/changes?after=0&limit=0", headers=b).status_code == 422
