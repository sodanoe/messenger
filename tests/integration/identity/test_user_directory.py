"""Directory uses minimal fields and does not create contacts or dialogs."""
from uuid import uuid4

import httpx

from tests.support.api import auth


def test_directory_paging_and_privacy(client, make_user):
    prefix = "directory_" + uuid4().hex[:8]
    alice, bob, carol, dave = (make_user(prefix + x) for x in ("a", "b", "c", "d"))
    a, d = auth(alice["token"]), auth(dave["token"])
    url = "/users/directory"
    assert httpx.get(str(client.base_url).rstrip("/") + url).status_code == 401
    first = client.get(url, params={"q": prefix, "limit": 1}, headers=a).raise_for_status().json()
    assert first["users"] == [{"id": bob["id"], "username": bob["username"], "avatar_url": None}]
    assert first["next_cursor"] == bob["username"]
    second = client.get(url, params={"q": prefix, "cursor": first["next_cursor"], "limit": 1}, headers=a).raise_for_status().json()
    assert second["users"][0]["id"] == carol["id"]
    last = client.get(url, params={"q": prefix, "cursor": second["next_cursor"], "limit": 1}, headers=a).raise_for_status().json()
    assert last["users"][0]["id"] == dave["id"] and last["next_cursor"] is None
    assert client.get("/contacts", headers=a).json() == []
    assert client.get("/chats/", headers=a).json()["chats"] == []
    assert any(u["id"] == bob["id"] for u in client.get(url, headers=a).raise_for_status().json()["users"])
    assert client.get(url, params={"limit": 101}, headers=a).status_code == 422

    client.post("/contacts", json={"username": carol["username"]}, headers=a).raise_for_status()
    client.post(f"/contacts/{carol['id']}/block", headers=a).raise_for_status()
    client.post("/contacts", json={"username": alice["username"]}, headers=d).raise_for_status()
    client.post(f"/contacts/{alice['id']}/block", headers=d).raise_for_status()
    assert client.get(url, params={"q": prefix}, headers=a).json()["users"] == first["users"]
    assert client.get("/users/search", params={"q": prefix}, headers=a).json() == first["users"]
    for target in (carol, dave):
        assert client.post("/chats/direct", json={"user_id": target["id"]}, headers=a).status_code == 403
    assert client.get("/chats/", headers=a).json()["chats"] == []
