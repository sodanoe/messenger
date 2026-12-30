"""News policy is enforced on canonical writes while preserving membership ACL."""
from uuid import uuid4

import pytest

from tests.support.api import auth


@pytest.mark.parametrize("visibility", ("public", "private"))
def test_news_channel_author_and_threads(client, make_user, visibility):
    owner, peer, outsider = make_user(), make_user(), make_user()
    a, b, c = auth(owner), auth(peer), auth(outsider)
    channel = client.post("/channels/", headers=a, json={
        "name": "News policy", "slug": "news-" + uuid4().hex[:12],
        "visibility": visibility, "posting_policy": "news",
    }).raise_for_status().json()
    cid = channel["id"]
    path = f"/chats/{cid}"
    channel_path = f"/channels/{cid}"
    def send(headers, **extra):
        return client.post(path + "/messages", headers=headers, json={"content": "News test", **extra})
    current_owner = a
    try:
        assert channel["posting_policy"] == "news" and channel["can_post"] is True
        client.post(path + "/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
        assert client.get(channel_path, headers=b).raise_for_status().json()["can_post"] is False
        assert send(b).status_code == 403
        assert send(c).status_code == 403
        root = send(a).raise_for_status().json()["id"]
        assert send(b, reply_to_id=root).status_code == 403
        send(b, thread_root_id=root).raise_for_status()
        client.post(f"{path}/messages/{root}/reactions", headers=b, json={"emoji": "👍"}).raise_for_status()
        assert client.patch(channel_path, headers=b, json={"author_ids": [peer["id"]]}).status_code == 403
        assert client.patch(channel_path, headers=a, json={"author_ids": [outsider["id"]]}).status_code == 400
        assert client.patch(channel_path, headers=a, json={"author_ids": [owner["id"]]}).status_code == 400
        client.patch(channel_path, headers=a, json={"author_ids": [peer["id"]]}).raise_for_status()
        assert client.get(channel_path, headers=b).raise_for_status().json()["can_post"] is True
        summary = next(item for item in client.get("/chats/", headers=b).raise_for_status().json()["chats"] if item["id"] == cid)
        assert summary["channel"]["posting_policy"] == "news" and summary["channel"]["can_post"] is True
        key = str(uuid4())
        sent = send(b, client_id=key).raise_for_status().json()
        client.patch(channel_path, headers=a, json={"author_ids": []}).raise_for_status()
        assert send(b).status_code == 403
        assert send(b, client_id=key).raise_for_status().json()["id"] == sent["id"]
        client.patch(channel_path, headers=a, json={"author_ids": [peer["id"]]}).raise_for_status()
        client.delete(channel_path + "/membership", headers=b).raise_for_status()
        client.post(path + "/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
        assert send(b).status_code == 403
        client.patch(channel_path, headers=a, json={"posting_policy": "open"}).raise_for_status()
        send(b).raise_for_status()
        client.patch(channel_path, headers=a, json={"posting_policy": "news"}).raise_for_status()
        client.patch(channel_path + "/ownership", headers=a, json={"user_id": peer["id"]}).raise_for_status()
        current_owner = b
        assert send(a).status_code == 403
        send(b).raise_for_status()
    finally:
        client.delete(path, headers=current_owner).raise_for_status()
