"""Album delivery/ACL on disposable integration stack."""
from uuid import uuid4

from tests.support.api import auth
from tests.support.media import make_jpeg_bytes
from tests.support.realtime import open_device, until_event


def upload(client, headers, number):
    return client.post("/media/upload", headers=headers, files={
        "file": (f"photo{number}.jpg", make_jpeg_bytes(10 + number, 10), "image/jpeg"),
    }).raise_for_status().json()


def attachment_ids(message):
    return [item["id"] for item in message["attachments"]]


def test_album_order_replay_gallery_thread_and_delete(client, make_user):
    owner, peer, outsider = [make_user() for _ in range(3)]
    a, b, x = map(auth, (owner, peer, outsider))
    cid = client.post("/chats/group", headers=a, json={
        "name": "Album", "member_ids": [peer["id"]],
    }).raise_for_status().json()["id"]
    path = f"/chats/{cid}"
    try:
        photos = [upload(client, a, i) for i in range(1, 4)]
        foreign = upload(client, x, 4)
        file = client.post("/media/files", headers=a, files={
            "file": ("sample.txt", b"sample", "text/plain"),
        }).raise_for_status().json()
        ordered = [photo["id"] for photo in reversed(photos)]
        body = {"media_ids": ordered, "client_id": str(uuid4())}
        assert client.post(path + "/messages", headers=a, json={"media_ids": [ordered[0], foreign["id"]]}).status_code == 404
        assert client.post(path + "/messages", headers=a, json={"media_ids": [ordered[0], file["id"]]}).status_code == 422
        assert client.post(path + "/messages", headers=a, json={"media_ids": [ordered[0], ordered[0]]}).status_code == 422
        for photo in photos:
            assert client.get(photo["url"], headers=b).status_code == 404
        with open_device(client, b) as device:
            message = client.post(path + "/messages", headers=a, json=body).raise_for_status().json()
            assert attachment_ids(message) == ordered
            assert message["media_url"] == photos[-1]["url"]
            event = until_event(device, "new_message")
            assert attachment_ids(event) == ordered
        mid = message["id"]
        retry = client.post(path + "/messages", headers=a, json=body).raise_for_status().json()
        assert retry["id"] == mid and retry["deduplicated"] is True
        assert attachment_ids(retry) == ordered
        assert client.post(path + "/messages", headers=a, json={**body, "media_ids": list(reversed(ordered))}).status_code == 409
        thread = client.post(path + "/messages", headers=a, json={
            "media_ids": ordered[:2], "thread_root_id": mid,
        }).raise_for_status().json()
        history = client.get(path + "/messages", headers=b).raise_for_status().json()["messages"]
        assert attachment_ids(next(item for item in history if item["id"] == mid)) == ordered
        assert attachment_ids(client.get(path + f"/threads/{mid}/messages", headers=b).raise_for_status().json()["messages"][0]) == ordered[:2]
        gallery = client.get(path + "/media", headers=b, params={"limit": 1}).raise_for_status().json()
        assert [item["attachment_id"] for item in gallery["media"]] == ordered[:2]
        assert gallery["next_cursor"] == thread["id"]
        gallery2 = client.get(path + "/media", headers=b, params={"cursor": gallery["next_cursor"], "limit": 1}).raise_for_status().json()
        assert [item["attachment_id"] for item in gallery2["media"]] == ordered
        for photo in photos:
            assert client.get(photo["url"], headers=b).status_code == 200
            assert client.get(photo["url"], headers=x).status_code == 404
        client.delete(path + f"/messages/{mid}", headers=a).raise_for_status()
        assert client.get(photos[0]["url"], headers=b).status_code == 404
        for photo in photos[1:]:
            assert client.get(photo["url"], headers=b).status_code == 200
        client.delete(path + f"/messages/{thread['id']}", headers=a).raise_for_status()
        for photo in photos:
            assert client.get(photo["url"], headers=a).status_code == 404
            assert client.get(photo["url"], headers=b).status_code == 404
    finally:
        client.delete(path, headers=a).raise_for_status()


def test_first_direct_album(client, make_user):
    owner, peer, outsider = [make_user() for _ in range(3)]
    a, b, x = map(auth, (owner, peer, outsider))
    photos = [upload(client, a, i) for i in range(1, 3)]
    ids = [photo["id"] for photo in photos]
    body = {"user_id": peer["id"], "media_ids": ids, "client_id": str(uuid4())}
    result = client.post("/chats/direct/messages", headers=a, json=body).raise_for_status().json()
    assert attachment_ids(result) == ids
    path = f"/chats/{result['chat_id']}"
    history = client.get(path + "/messages", headers=b).raise_for_status().json()["messages"]
    assert attachment_ids(history[0]) == ids
    assert client.get(path + "/messages", headers=x).status_code == 403
    for photo in photos:
        assert client.get(photo["url"], headers=x).status_code == 404
    retry = client.post("/chats/direct/messages", headers=a, json=body).raise_for_status().json()
    assert retry["id"] == result["id"] and retry["deduplicated"]
    client.delete(path + f"/messages/{result['id']}", headers=a).raise_for_status()
    for photo in photos:
        assert client.get(photo["url"], headers=b).status_code == 404


def _image_block(attachment_id, *, size="m", align="center", caption="Photo"):
    return {"type": "image", "attachment_id": attachment_id, "size": size,
            "align": align, "alt": "Test photograph", "caption": caption}


def _rich_payload(blocks, **fields):
    return {"content_format": "rich-v1", "rich_content": {"blocks": blocks},
            "client_id": str(uuid4()), **fields}


def _rich_edit(blocks, revision):
    return {"content_format": "rich-v1", "rich_content": {"blocks": blocks},
            "expected_content_revision": revision}


def _paragraph(text):
    return {"type": "paragraph", "runs": [{"text": text, "marks": []}]}


def test_ten_photo_news_album_rich_layout_and_permissions(client, make_user):
    """Ten real, distinct image records; mixed rich layout and channel/thread policy."""
    import httpx

    owner, peer, outsider = [make_user() for _ in range(3)]
    a, b, x = map(auth, (owner, peer, outsider))
    base = str(client.base_url).rstrip("/")
    v1_base = base if base.endswith("/api/v1") else base + "/api/v1"
    with httpx.Client(base_url=v1_base, timeout=client.timeout, trust_env=False) as api:
        assert api.get("/capabilities").raise_for_status().json()["rich_v1_write_enabled"] is True
        cid = api.post("/channels/", headers=a, json={
            "name": "Ten photo album", "slug": "album-" + uuid4().hex[:12],
            "visibility": "private", "posting_policy": "news",
        }).raise_for_status().json()["id"]
        path = f"/chats/{cid}"
        messages = path + "/messages"
        rich = messages + "/rich"
        try:
            api.post(path + "/members", headers=a, json={"user_id": peer["id"]}).raise_for_status()
            photos = [upload(client, a, i) for i in range(1, 12)]
            ids = [photo["id"] for photo in photos]
            assert len(set(ids)) == 11
            ordered = ids[:10][::-1]
            peer_photo = upload(client, b, 12)
            text_file = client.post("/media/files", headers=a, files={
                "file": ("sample.txt", b"sample", "text/plain"),
            }).raise_for_status().json()

            # Real uploads make the 10/11 boundary meaningful, not just validation
            # over arbitrary integer IDs.
            assert api.post(messages, headers=a, json={"media_ids": ids}).status_code == 422
            eleven = [_image_block(mid) for mid in ids]
            assert api.post(rich, headers=a, json=_rich_payload(eleven, media_ids=ids)).status_code == 422
            assert api.post(messages, headers=b, json={"media_ids": [peer_photo["id"]]}).status_code == 403
            assert client.get(photos[0]["url"], headers=b).status_code == 404

            root = api.post(messages, headers=a, json={
                "content": "Ten photo album", "media_ids": ordered, "client_id": str(uuid4()),
            }).raise_for_status().json()
            assert attachment_ids(root) == ordered
            assert root["media_url"] == photos[9]["url"]
            gallery = api.get(path + "/media", headers=b, params={"limit": 1}).raise_for_status().json()
            assert [item["attachment_id"] for item in gallery["media"]] == ordered
            assert gallery["next_cursor"] is None

            # Member can write a thread comment despite restricted top-level posting.
            thread = api.post(messages, headers=b, json={
                "media_id": peer_photo["id"], "thread_root_id": root["id"], "content": "Comment",
            }).raise_for_status().json()
            thread_path = path + f"/threads/{root['id']}/messages"
            assert attachment_ids(api.get(thread_path, headers=a).raise_for_status().json()["messages"][0]) == [peer_photo["id"]]
            assert client.get(peer_photo["url"], headers=a).status_code == 200
            assert api.get(thread_path, headers=x).status_code == 403

            # Mixed text/image document order does not have to match album order.
            # Rich blocks refer to already attached IDs, never to URLs.
            blocks = [_paragraph("First paragraph")]
            for index, mid in enumerate(ordered[::-1]):
                blocks.append(_image_block(mid, size=("s", "m", "l", "full")[index % 4],
                                           align=("left", "center", "right")[index % 3],
                                           caption=f"Picture {index + 1}"))
                if index == 4:
                    blocks.append(_paragraph("Middle paragraph"))
            blocks.append(_paragraph("Final paragraph"))
            invalid = [_image_block(ids[10])]
            assert api.post(rich, headers=a, json=_rich_payload(invalid, media_ids=ordered)).status_code == 422
            assert api.post(rich, headers=a, json=_rich_payload(
                [_image_block(text_file["id"])], media_id=text_file["id"]),
            ).status_code == 422

            payload = _rich_payload(blocks, media_ids=ordered)
            sent = api.post(rich, headers=a, json=payload).raise_for_status().json()
            mid, revision = sent["id"], sent["content_revision"]
            assert sent["rich_content"]["blocks"] == blocks
            assert attachment_ids(sent) == ordered
            expected_projection = "\n".join(
                "[Image] " + block["caption"] if block["type"] == "image" else block["runs"][0]["text"]
                for block in blocks
            )
            assert sent["content"] == expected_projection
            assert api.post(rich, headers=a, json=payload).raise_for_status().json()["deduplicated"] is True

            edit_url = messages + f"/{mid}/rich"
            invalid_edit = _rich_edit(invalid, revision)
            assert api.put(edit_url, headers=a, json=invalid_edit).status_code == 422
            updated_blocks = [dict(block, size="full", align="right") if index == 1 else block
                              for index, block in enumerate(blocks)]
            assert api.put(edit_url, headers=b, json=_rich_edit(updated_blocks, revision)).status_code == 403
            assert api.put(edit_url, headers=x, json=_rich_edit(updated_blocks, revision)).status_code == 403
            edited = api.put(edit_url, headers=a, json=_rich_edit(updated_blocks, revision)).raise_for_status().json()
            assert edited["rich_content"]["blocks"] == updated_blocks
            assert edited["content"] == expected_projection
            assert edited["content_revision"] != revision
            assert api.put(edit_url, headers=a, json=_rich_edit(blocks, revision)).status_code == 409

            # Current and legacy clients both receive the plain fallback and first
            # media URL; current clients additionally render every rich block.
            for reader in (api, client):
                rows = reader.get(messages, headers=b, params={"mark_read": False}).raise_for_status().json()["messages"]
                message = next(item for item in rows if item["id"] == mid)
                assert message["content"] == expected_projection
                assert message["media_url"] == photos[9]["url"]
                assert attachment_ids(message) == ordered
                if reader is api:
                    assert message["rich_content"]["blocks"] == updated_blocks
                    assert message["content_revision"] == edited["content_revision"]
            assert api.get(messages, headers=x).status_code == 403
            for photo in photos[:10]:
                assert client.get(photo["url"], headers=b).status_code == 200
                assert client.get(photo["url"], headers=x).status_code == 404

            # Single-media legacy compatibility remains intact, including a
            # non-image attachment; then all uploaded records can be cleaned.
            single = api.post(messages, headers=a, json={"media_id": ids[10]}).raise_for_status().json()
            assert single["media_url"] == photos[10]["url"]
            assert attachment_ids(single) == [ids[10]]
            generic = api.post(messages, headers=a, json={"media_id": text_file["id"]}).raise_for_status().json()
            assert generic["attachment"]["url"] == text_file["url"]
            api.delete(f"/channels/{cid}/membership", headers=b).raise_for_status()
            assert api.get(messages, headers=b).status_code == 403
            for photo in photos:
                assert client.get(photo["url"], headers=b).status_code == 404
        finally:
            api.delete(path, headers=a).raise_for_status()
