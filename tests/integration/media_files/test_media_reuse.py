"""Client SHA hints never create new bytes or reveal another account's upload."""
import hashlib
import os

import httpx

from tests.support.api import BASE_URL, auth
from tests.support.media import make_jpeg_bytes


def hint(data, name="same.txt", kind="file", mime=None):
    return {"kind":kind,"raw_sha256":hashlib.sha256(data).hexdigest(),
            "raw_size":len(data),"original_name":name, **({"image_mime":mime} if mime else {})}


def test_preflight_accessible_owned_attachment_only(client, make_user):
    owner, sender, outsider = make_user(), make_user(), make_user()
    a, b, c = map(auth, (owner,sender,outsider))
    data = b"private reuse hint"
    request = hint(data)
    assert client.post("/media/reuse",json=request).status_code == 401
    assert client.post("/media/reuse",headers=b,json=request).raise_for_status().json() == {"media":None}
    uploaded = client.post("/media/files",headers=b,files={"file":("old.txt",data,"text/plain")}).raise_for_status().json()
    group = client.post("/chats/group",headers=a,json={"name":"Reuse privacy","member_ids":[sender["id"]]}).raise_for_status().json()["id"]
    try:
        # Even with possession of the exact hash, no other uploader can reuse.
        for headers in (a,c):
            assert client.post("/media/reuse",headers=headers,json=request).raise_for_status().json() == {"media":None}
        assert client.post("/media/reuse",headers=b,json={**request,"raw_size":len(data)+1}).raise_for_status().json() == {"media":None}
        assert client.post("/media/reuse",headers=b,json={**request,"raw_sha256":"x"*64}).status_code == 422
        assert client.post("/media/reuse",headers=b,json={**request,"raw_size":21*1024**2}).status_code == 413
        client.post(f"/chats/{group}/messages",headers=b,json={"media_id":uploaded["id"]}).raise_for_status()
        assert client.get(uploaded["url"],headers=a).raise_for_status().content == data
        assert client.post("/media/reuse",headers=a,json=request).raise_for_status().json() == {"media":None}
        client.delete(f"/chats/{group}/members/{sender['id']}",headers=b).raise_for_status()
        assert client.get(uploaded["url"],headers=b).status_code == 404
        assert client.post("/media/reuse",headers=b,json=request).raise_for_status().json() == {"media":None}
        # The sender who really does have the original bytes may upload them
        # normally; this creates a fresh own accessible logical reference.
        fresh = client.post("/media/files",headers=b,files={"file":("new.txt",data,"text/plain")}).raise_for_status().json()
        with httpx.Client(base_url=os.getenv("SECOND_BASE_URL") or BASE_URL, timeout=10) as api:
            response = api.post("/media/reuse",headers=b,json=request).raise_for_status()
            assert response.headers["cache-control"] == "private, no-store"
            reused = response.json()["media"]
            assert reused["id"] not in (uploaded["id"],fresh["id"])
            assert reused["url"] != fresh["url"] and reused["original_name"] == request["original_name"]
            assert api.get(reused["url"],headers=b).raise_for_status().content == data
            assert api.get(reused["url"],headers=a).status_code == 404
    finally:
        client.delete(f"/chats/{group}",headers=a).raise_for_status()


def test_image_preflight_respects_profile(client, make_user, admin_token):
    user = make_user()
    headers = auth(user)
    data = make_jpeg_bytes()
    request = hint(data,"photo.jpg","image","image/jpeg")
    first = client.post("/media/upload",headers=headers,files={"file":("another.jpg",data,"image/jpeg")}).raise_for_status().json()
    reused = client.post("/media/reuse",headers=headers,json=request).raise_for_status().json()["media"]
    assert first["url"] != reused["url"]
    assert client.get(first["url"],headers=headers).raise_for_status().content == client.get(reused["url"],headers=headers).raise_for_status().content
    assert client.post("/media/reuse",headers=headers,json={**request,"image_mime":"image/png"}).raise_for_status().json() == {"media":None}
    admin = auth(admin_token)
    policy = client.get("/admin/media-settings",headers=admin).raise_for_status().json()
    try:
        client.patch("/admin/media-settings",headers=admin,json={"quality":80 if policy["quality"] != 80 else 45}).raise_for_status()
        assert client.post("/media/reuse",headers=headers,json=request).raise_for_status().json() == {"media":None}
    finally:
        client.patch("/admin/media-settings",headers=admin,json={"quality":policy["quality"]}).raise_for_status()


def test_preflight_separate_lookup_budget_and_shared_upload_budget(client, make_user, redis_client):
    user = make_user()
    headers = auth(user)
    data = b"rate limit source"
    client.post("/media/files",headers=headers,files={"file":("old.txt",data,"text/plain")}).raise_for_status()
    lookup_key = f"media:reuse-attempts:{user['id']}"
    write_key = f"media:upload-attempts:{user['id']}"
    try:
        redis_client.set(write_key,120,ex=60)
        # Failed lookup does not consume an upload attempt.
        assert client.post("/media/reuse",headers=headers,json=hint(b"new unseen bytes")).raise_for_status().json() == {"media":None}
        assert redis_client.get(write_key) == "120"
        assert client.post("/media/reuse",headers=headers,json=hint(data)).status_code == 429
        redis_client.delete(write_key)
        assert client.post("/media/reuse",headers=headers,json=hint(data)).raise_for_status().json()["media"]["id"]
        assert redis_client.get(write_key) == "1"
        redis_client.set(lookup_key,120,ex=60)
        assert client.post("/media/reuse",headers=headers,json=hint(b"new unseen bytes")).status_code == 429
    finally:
        redis_client.delete(lookup_key,write_key)
