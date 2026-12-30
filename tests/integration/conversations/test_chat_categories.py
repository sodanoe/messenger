"""Private categories on the disposable API/PostgreSQL stack."""
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx

from tests.support.api import auth, get_chat
from tests.support.realtime import open_device, until_event


PATH = "/chat-categories/"


def state(client, headers):
    return client.get(PATH, headers=headers).raise_for_status().json()


def create(client, headers, name, revision):
    return client.post(PATH, headers=headers, json={"name": name, "expected_revision": revision}).raise_for_status().json()


def assign(client, headers, cid, category_id, revision):
    return client.put(f"{PATH}assignments/{cid}", headers=headers, json={
        "category_id": category_id, "expected_revision": revision,
    }).raise_for_status().json()


def test_personal_categories_preserve_favorites_archive_history_and_memberships(client, make_user):
    owner, peer, outsider = [make_user() for _ in range(3)]
    a, b, x = map(auth, (owner, peer, outsider))
    group = client.post("/chats/group", headers=a, json={
        "name": "Category group", "member_ids": [peer["id"]],
    }).raise_for_status().json()["id"]
    channel = client.post("/channels/", headers=a, json={
        "name": "Category channel", "slug": "category-" + uuid4().hex[:12], "visibility": "private",
    }).raise_for_status().json()["id"]
    client.post("/contacts", headers=a, json={"username": peer["username"]}).raise_for_status()
    direct = client.post("/chats/direct", headers=a, json={"user_id": peer["id"]}).raise_for_status().json()["id"]
    foreign_chat = client.post("/chats/group", headers=x, json={
        "name": "Independent group", "member_ids": [],
    }).raise_for_status().json()["id"]
    try:
        posted = client.post(f"/chats/{group}/messages", headers=a, json={"content": "Preserve historical message"}).raise_for_status().json()
        client.patch(f"/chats/{group}/favorite", headers=a, json={"favorite": True}).raise_for_status()
        client.patch(f"/chats/{channel}/archive", headers=a, json={"archived": True}).raise_for_status()
        # Existing chat API has no mandatory category fields or category-based sorting.
        keys = ("updated_at", "last_message_id", "favorite", "archived", "hidden")
        before = {cid: {key: get_chat(client, a, cid).get(key) for key in keys} for cid in (direct, group, channel)}
        initial = state(client, a)
        assert not initial["categories"] and not initial["assignments"]
        assert client.get(PATH).status_code in (401, 403)

        with open_device(client, a) as actor, open_device(client, b) as other:
            for socket in (actor, other):
                socket.send("ping:sync")
                until_event(socket, "pong")
            first = create(client, a, "  Работа  ", initial["revision"])
            event = until_event(actor, "chat_categories_updated")
            assert event == {"type": "chat_categories_updated", "user_id": owner["id"]}
            other.send("ping:sync")
            # Category invalidation must never be broadcast to chat peer.
            while True:
                frame = json.loads(other.recv(timeout=5))
                assert frame["type"] != "chat_categories_updated"
                if frame["type"] == "pong":
                    break

        category = first["categories"][0]["id"]
        assert first["categories"] == [{"id": category, "name": "Работа", "position": 0}]
        assert client.post(PATH, headers=a, json={"name": "РАБОТА", "expected_revision": first["revision"]}).status_code == 409
        second = create(client, a, "Друзья", first["revision"])
        friends = second["categories"][1]["id"]
        assert client.patch(PATH + str(category), headers=a, json={
            "name": "Stale", "expected_revision": first["revision"],
        }).status_code == 409
        ordered = client.put(PATH + "order", headers=a, json={
            "category_ids": [friends, category], "expected_revision": second["revision"],
        }).raise_for_status().json()
        assert [item["id"] for item in ordered["categories"]] == [friends, category]
        assert [item["position"] for item in ordered["categories"]] == [0, 1]
        assert client.put(PATH + "order", headers=a, json={
            "category_ids": [category], "expected_revision": ordered["revision"],
        }).status_code == 422

        layout = ordered
        for cid in (direct, group, channel):
            layout = assign(client, a, cid, category, layout["revision"])
        assert {item["chat_id"] for item in layout["assignments"]} == {direct, group, channel}
        for cid in (direct, group, channel):
            row = get_chat(client, a, cid)
            assert {key: row.get(key) for key in keys} == before[cid]
            assert "category_id" not in row
        assert state(client, b)["categories"] == []
        peer_layout = create(client, b, "Работа", state(client, b)["revision"])
        peer_category = peer_layout["categories"][0]["id"]
        peer_layout = assign(client, b, group, peer_category, peer_layout["revision"])
        assert client.put(f"{PATH}assignments/{group}", headers=a, json={
            "category_id": peer_category, "expected_revision": layout["revision"],
        }).status_code == 404
        assert client.put(f"{PATH}assignments/{foreign_chat}", headers=a, json={
            "category_id": category, "expected_revision": layout["revision"],
        }).status_code == 404
        assert client.request("DELETE", PATH + str(category), headers=x, json={
            "expected_revision": state(client, x)["revision"],
        }).status_code == 404
        renamed = client.patch(PATH + str(category), headers=a, json={
            "name": "Проекты", "expected_revision": layout["revision"],
        }).raise_for_status().json()
        assert renamed["categories"][1] == {"id": category, "name": "Проекты", "position": 1}
        deleted = client.request("DELETE", PATH + str(category), headers=a, json={
            "expected_revision": renamed["revision"],
        }).raise_for_status().json()
        assert deleted["categories"] == [{"id": friends, "name": "Друзья", "position": 0}]
        assert deleted["assignments"] == []
        assert state(client, b) == peer_layout
        assert get_chat(client, a, group)["favorite"]
        assert get_chat(client, a, channel)["archived"]
        history = client.get(f"/chats/{group}/messages", headers=b).raise_for_status().json()["messages"]
        assert any(item["id"] == posted["id"] and item["content"] == "Preserve historical message" for item in history)
        # Membership removal clears a preference via the membership row's lifecycle.
        client.delete(f"/chats/{group}/members/{peer['id']}", headers=a).raise_for_status()
        after_removal = state(client, b)
        assert after_removal["assignments"] == [] and after_removal["revision"] != peer_layout["revision"]
        client.post(f"/chats/{group}/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
        assert state(client, b)["assignments"] == []
        assert client.put(f"{PATH}assignments/{group}", headers=b, json={
            "category_id": peer_category, "expected_revision": peer_layout["revision"],
        }).status_code == 409
        # Account deletion also clears categories/layout and memberships safely.
        assign(client, b, group, peer_category, state(client, b)["revision"])
        assert client.delete("/users/me", headers=b).status_code == 204
        assert client.get(PATH, headers=b).status_code in (401, 403)
        assert any(item["id"] == posted["id"] for item in client.get(f"/chats/{group}/messages", headers=a).raise_for_status().json()["messages"])
    finally:
        client.patch(f"/chats/{channel}/archive", headers=a, json={"archived": False})
        for cid in (direct, group, channel):
            client.delete(f"/chats/{cid}", headers=a)
        client.delete(f"/chats/{foreign_chat}", headers=x).raise_for_status()


def test_category_revision_serializes_concurrent_writes(client, make_user):
    user = make_user()
    headers = auth(user)
    revision = state(client, headers)["revision"]
    base = str(client.base_url).rstrip("/")

    def send(name):
        with httpx.Client(base_url=base, timeout=15, trust_env=False) as other:
            response = other.post(PATH, headers=headers, json={"name": name, "expected_revision": revision})
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, ("First", "Second")))
    assert sorted(results) == [201, 409]
    current = state(client, headers)
    assert len(current["categories"]) == 1
    assert current["revision"] != revision
    assert client.request("DELETE", PATH + str(current["categories"][0]["id"]), headers=headers, json={
        "expected_revision": current["revision"],
    }).raise_for_status().json()["categories"] == []
