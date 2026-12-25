"""Run only INSIDE a disposable API container; asserts actual files on disk.
docker compose exec -T -e MESSENGER_LIFECYCLE_SMOKE=1 -e ADMIN_PASSWORD app python - < tests/ops/attachment_lifecycle_smoke.py
"""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import urllib.request
import uuid

if os.environ.get("MESSENGER_LIFECYCLE_SMOKE") != "1":
    raise SystemExit("Disposable test stack only")
from sqlalchemy import select, update  # noqa: E402 - guard before app imports
from app.core.config import settings  # noqa: E402 - guard before app imports
from app.core.database import AsyncSessionLocal  # noqa: E402 - guard before app imports
from app.models import ChatMessage, MediaFile  # noqa: E402 - guard before app imports
from app.services.media_service import MediaService  # noqa: E402 - guard before app imports


def call(path, token=None, method="POST", body=None, raw=None, content_type=None, expected=200):
    req = urllib.request.Request("http://127.0.0.1:8000/api/v1"+path, method=method)
    if token:
        req.add_header("Authorization", "Bearer "+token)
    if body is not None:
        raw = json.dumps(body).encode()
        content_type = "application/json"
    if content_type:
        req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, data=raw, timeout=10) as response:
        assert response.status == expected, response.status
        data = response.read()
        return json.loads(data) if data else None


def upload(token):
    boundary = uuid.uuid4().hex
    payload = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="smoke.txt"\r\n'
               f'Content-Type: text/plain\r\n\r\nfile smoke\r\n--{boundary}--\r\n').encode()
    return call("/media/files", token, raw=payload, content_type=f"multipart/form-data; boundary={boundary}")


def file_path(media):
    return Path(settings.MEDIA_DIR) / media["url"].removeprefix("/media/")


async def main():
    admin = call("/auth/login", body={"username":settings.ADMIN_USERNAME,"password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    invite = call("/auth/invite", admin)["code"]
    user = call("/auth/register", body={"username":"qa_file_"+uuid.uuid4().hex[:8],"password":uuid.uuid4().hex,"invite_code":invite})["access_token"]
    chats = []
    try:
        for i in range(2):
            chats.append(call("/chats/group", user, body={"name":f"file lifetime {i}","member_ids":[]}, expected=201)["id"])
        shared = upload(user)
        assert file_path(shared).is_file()
        messages = [call(f"/chats/{cid}/messages",user,body={"media_id":shared["id"]},expected=201)["id"] for cid in chats]
        call(f"/chats/{chats[0]}/messages/{messages[0]}",user,"DELETE",expected=204)
        assert file_path(shared).is_file(), "Other chat still references the file"
        call(f"/chats/{chats[1]}",user,"DELETE",expected=204)
        chats.pop()
        assert not file_path(shared).exists(), "Last deletion must physically unlink the file"

        recent, abandoned, live, legacy = (upload(user) for _ in range(4))
        for item in (live, legacy):
            message = call(f"/chats/{chats[0]}/messages",user,body={"media_id":item["id"]},expected=201)
            item["message_id"] = message["id"]
        async with AsyncSessionLocal() as db:
            age = datetime.now(timezone.utc)-timedelta(days=2)
            await db.execute(update(MediaFile).where(MediaFile.id.in_([abandoned["id"],live["id"]])).values(created_at=age))
            await db.execute(update(ChatMessage).where(ChatMessage.id==legacy["message_id"]).values(is_deleted=True))
            await db.commit()
            assert await MediaService(db).cleanup_old_files() >= 2
            remaining = set(await db.scalars(select(MediaFile.id).where(MediaFile.id.in_([recent["id"],abandoned["id"],live["id"],legacy["id"]]))))
            assert remaining == {recent["id"],live["id"]}, remaining
        for item in (abandoned, legacy):
            assert not file_path(item).exists(), "Abandoned/legacy files must be removed"
        for item in (recent, live):
            assert file_path(item).is_file(), "Recent draft/live file must survive"
        print("PASS: physical deletion, shared references, abandoned/legacy cleanup and live retention")
    finally:
        for cid in chats:
            call(f"/chats/{cid}",user,"DELETE",expected=204)
        call("/users/me",user,"DELETE",expected=204)


if __name__ == "__main__":
    asyncio.run(main())
