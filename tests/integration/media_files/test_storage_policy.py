"""Storage dashboard and runtime cap on a disposable two-worker test stack."""
import io
import os
import random

import httpx
from PIL import Image

from tests.support.api import BASE_URL, auth


def attachment(client, headers, size):
    return client.post("/media/files", headers=headers, files={"file": ("quota.txt", b"x" * size, "text/plain")})


def test_storage_overview_and_runtime_upload_limit(client, admin_token, make_user):
    user, delegate = make_user(), make_user()
    member, delegated, admin = auth(user), auth(delegate), auth(admin_token)
    role_path = f"/admin/users/{delegate['id']}/role"
    assert client.get("/admin/storage", headers=member).status_code == 403
    assert client.get("/media/policy").status_code == 401
    assert client.patch("/admin/storage-policy", headers=member, json={"max_upload_mb":1}).status_code == 403
    client.patch(role_path, headers=admin, json={"role":"admin"}).raise_for_status()
    try:
        # Seed only synthetic test data before first sample. The cache may
        # legitimately lag uploads, but policy reads must always be fresh.
        initial = client.get("/media/policy", headers=member).raise_for_status().json()
        original = initial["max_upload_mb"]
        assert attachment(client, member, 8).status_code == 200
        overview = client.get("/admin/storage", headers=delegated).raise_for_status()
        assert overview.headers.get("cache-control") == "private, no-store"
        stats = overview.json()
        assert stats["database_bytes"] > 0
        assert stats["attachment_count"] >= 1 and stats["attachment_bytes"] >= 8
        assert stats["disk_total_bytes"] > 0 and 0 <= stats["disk_free_bytes"] <= stats["disk_total_bytes"]
        assert stats["hard_max_upload_mb"] >= original
        assert stats["max_upload_mb"] == original
        assert "path" not in stats and "users" not in stats
        assert client.get("/admin/storage", headers=admin).raise_for_status().json()["sampled_at"] == stats["sampled_at"]
        assert client.patch("/admin/storage-policy", headers=delegated, json={"max_upload_mb":1}).status_code == 403
        assert client.patch("/admin/storage-policy", headers=admin, json={"max_upload_mb":True}).status_code == 422
        assert client.patch("/admin/storage-policy", headers=admin, json={"max_upload_mb":stats["hard_max_upload_mb"]+1}).status_code == 422
        client.patch("/admin/storage-policy", headers=admin, json={"max_upload_mb":1}).raise_for_status()
        with httpx.Client(base_url=os.getenv("SECOND_BASE_URL") or BASE_URL, timeout=10) as second:
            policy = second.get("/media/policy",headers=member).raise_for_status()
            assert policy.headers.get("cache-control") == "private, no-store"
            assert policy.json() == {"max_upload_mb":1,"max_upload_bytes":1024**2}
            assert second.get("/admin/media-settings",headers=admin).raise_for_status().json()["max_upload_mb"] == 1
            assert second.get("/admin/storage",headers=admin).raise_for_status().json()["max_upload_mb"] == 1
            assert attachment(second,member,1024**2).status_code == 200
            assert attachment(second,member,1024**2+1).status_code == 413
            image=io.BytesIO()
            Image.frombytes("RGB",(1024,512),random.Random(42).randbytes(1024*512*3)).save(image,format="PNG")
            content=image.getvalue()
            assert len(content)>1024**2
            for path in ("/media/upload","/users/me/avatar"):
                resp=second.post(path,headers=member,files={"file":("large.png",content,"image/png")})
                assert resp.status_code==413, (path, resp.status_code)
        # Ensure malformed requests do not silently reset protection.
        assert client.patch("/admin/storage-policy",headers=admin,json={}).status_code == 422
        assert client.get("/media/policy",headers=member).raise_for_status().json()["max_upload_mb"] == 1
    finally:
        client.patch("/admin/storage-policy", headers=admin, json={"max_upload_mb":None}).raise_for_status()
        client.patch(role_path, headers=admin, json={"role":"member"}).raise_for_status()
    assert client.get("/media/policy",headers=member).raise_for_status().json()["max_upload_mb"] == stats["hard_max_upload_mb"]
