"""Metadata edits keep ACL, slug, membership and message history unchanged."""
from uuid import uuid4

from tests.support.api import auth


def test_channel_metadata_acl_search_and_immutable_address(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(alice["token"]), auth(bob["token"]), auth(outsider["token"])
    slug = "metadata-" + uuid4().hex[:8]
    public = client.post("/channels/", headers=a, json={
        "name": "Original title", "slug": slug, "description": "Original description", "visibility": "public",
    }).raise_for_status().json()
    private = client.post("/channels/", headers=a, json={
        "name": "Secret project", "slug": slug + "-private", "description": "private keyword", "visibility": "private",
    }).raise_for_status().json()
    try:
        p = f"/channels/{public['id']}"
        h = f"/channels/{private['id']}"
        client.post(p + "/join", headers=b).raise_for_status()
        message = client.post(f"/chats/{public['id']}/messages", headers=b, json={"content": "history retained"}).raise_for_status().json()
        assert client.patch(p, headers=b, json={"name": "No"}).status_code == 403
        assert client.patch(h, headers=c, json={"name": "No"}).status_code == 404
        assert client.patch(h, headers=a, json={"visibility": "public", "name": "No"}).status_code == 422
        updated = client.patch(p, headers=a, json={"name": " Revised title ", "description": "unique quarterly plans"}).raise_for_status().json()
        assert updated["name"] == "Revised title" and updated["description"] == "unique quarterly plans"
        assert updated["slug"] == public["slug"] and updated["visibility"] == "public"
        assert client.get(p, headers=b).json()["role"] == "member"
        assert client.get(p, headers=b).json()["name"] == "Revised title"
        history = client.get(f"/chats/{public['id']}/messages", headers=b).json()["messages"]
        assert history[0]["id"] == message["id"]
        assert client.get("/channels/", params={"q": "QUARTERLY"}, headers=c).json()["channels"][0]["id"] == public["id"]
        assert client.get("/channels/", params={"q": "#" + slug}, headers=c).json()["channels"][0]["id"] == public["id"]
        assert client.get("/channels/", params={"q": "private keyword"}, headers=c).json()["channels"] == []
        assert client.get("/channels/", params={"q": "Secret project"}, headers=c).json()["channels"] == []
        assert client.get("/channels/", params={"q": "%"}, headers=c).json()["channels"] == []
        assert client.patch(h, headers=a, json={"description": ""}).raise_for_status().json()["description"] == ""
        assert client.get(h, headers=a).json()["visibility"] == "private"
        assert client.patch(f"/chats/{public['id']}/name", headers=a, json={"name": "Bypass"}).status_code == 400
    finally:
        for item in (public, private):
            client.delete(f"/chats/{item['id']}", headers=a).raise_for_status()


def test_group_admin_can_rename_without_resetting_history(client, make_user):
    alice, bob, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(alice["token"]), auth(bob["token"]), auth(outsider["token"])
    group = client.post("/chats/group", headers=a, json={
        "name": "Old group", "member_ids": [bob["id"]],
    }).raise_for_status().json()["id"]
    path = f"/chats/{group}/name"
    try:
        client.post(f"/chats/{group}/messages", headers=b, json={"content": "persistent"}).raise_for_status()
        assert client.patch(path, headers=b, json={"name": "No"}).status_code == 403
        assert client.patch(path, headers=c, json={"name": "No"}).status_code == 404
        assert client.patch(path, headers=a, json={"name": "   "}).status_code == 422
        assert client.patch(path, headers=a, json={"name": " New group "}).status_code == 204
        for headers in (a, b):
            assert next(ch for ch in client.get("/chats/", headers=headers).json()["chats"] if ch["id"] == group)["name"] == "New group"
        assert client.get(f"/chats/{group}/messages", headers=b).json()["messages"][0]["content"] == "persistent"
    finally:
        client.delete(f"/chats/{group}", headers=a).raise_for_status()
