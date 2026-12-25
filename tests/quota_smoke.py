"""Disposable stack only: MEDIA_STORAGE_LIMIT_MB=2, MEDIA_USER_LIMIT_MB=1."""
import io
import os
import uuid
from urllib.parse import urlparse

import httpx
from PIL import Image


def main():
    base = os.environ["BASE_URL"]
    if os.environ.get("MESSENGER_QUOTA_SMOKE") != "1" or urlparse(base).hostname not in ("127.0.0.1","localhost"):
        raise SystemExit("Disposable loopback test stack only")
    with httpx.Client(base_url=base,timeout=15) as client:
        def auth(token):
            return {"Authorization":"Bearer "+token}
        admin=client.post("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]}).raise_for_status().json()["access_token"]
        users=[]
        try:
            for _ in range(3):
                invite=client.post("/auth/invite",headers=auth(admin)).raise_for_status().json()["code"]
                user=client.post("/auth/register",json={"username":"quota-"+uuid.uuid4().hex[:8],"password":"quota-test-1234","invite_code":invite}).raise_for_status().json()["access_token"]
                users.append(auth(user))
            a,b,c=users
            def upload(headers, size):
                return client.post("/media/files",headers=headers,files={"file":("quota.txt",b"x"*size,"text/plain")})
            buf=io.BytesIO()
            Image.new("RGB",(32,32),(30,40,50)).save(buf,format="PNG")
            def avatar(headers):
                return client.post("/users/me/avatar",headers=headers,files={"file":("avatar.png",buf.getvalue(),"image/png")})
            media=upload(a,1024**2).raise_for_status().json()
            assert upload(a,1).status_code==413
            assert avatar(a).status_code==413
            upload(b,1024**2).raise_for_status()
            assert upload(c,1).status_code==507
            group=client.post("/chats/group",headers=a,json={"name":"quota prueba","member_ids":[]}).raise_for_status().json()["id"]
            try:
                message=client.post(f"/chats/{group}/messages",headers=a,json={"media_id":media["id"]}).raise_for_status().json()["id"]
                client.delete(f"/chats/{group}/messages/{message}",headers=a).raise_for_status()
                assert client.get(media["url"],headers=a).status_code==404
                upload(c,1).raise_for_status()
                avatar(a).raise_for_status()
            finally:
                client.delete(f"/chats/{group}",headers=a).raise_for_status()
            print("PASS: user quota shared with avatars, global quota, and immediate reclaimed space")
        finally:
            for headers in users:
                client.delete("/users/me",headers=headers)


if __name__=="__main__":
    main()
