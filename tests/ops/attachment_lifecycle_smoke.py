"""Run only INSIDE a disposable API container; asserts actual files on disk.
docker compose exec -T -e MESSENGER_LIFECYCLE_SMOKE=1 -e ADMIN_PASSWORD app python - < tests/ops/attachment_lifecycle_smoke.py
"""
import asyncio
import hashlib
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
from app.core.database import AsyncSessionLocal, engine  # noqa: E402 - guard before app imports
from app.models import ChatMessage, MediaBlob, MediaFile  # noqa: E402 - guard before app imports
from app.services.media_service import MediaService  # noqa: E402 - guard before app imports


def call(path, token=None, method="POST", body=None, raw=None, content_type=None, expected=200, base_url=None):
    req = urllib.request.Request((base_url or os.environ.get("BASE_URL", "http://127.0.0.1:8000/api/v1"))+path, method=method)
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


def upload(token, data=b"file smoke", name="smoke.txt", base_url=None):
    boundary = uuid.uuid4().hex
    payload = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
               f'Content-Type: text/plain\r\n\r\n').encode() + data + f'\r\n--{boundary}--\r\n'.encode()
    return call("/media/files", token, raw=payload, content_type=f"multipart/form-data; boundary={boundary}", base_url=base_url)


async def blob_info(media):
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(MediaBlob.id, MediaBlob.path, MediaBlob.raw_sha256,
                                        MediaBlob.output_sha256, MediaBlob.size)
                                 .join(MediaFile, MediaFile.blob_id == MediaBlob.id)
                                 .where(MediaFile.id == media["id"]))).one()


def file_path(row):
    return Path(settings.MEDIA_DIR) / row.path.removeprefix("/media/")


async def main():
    admin = call("/auth/login", body={"username":settings.ADMIN_USERNAME,"password":os.environ["ADMIN_PASSWORD"]})["access_token"]
    invite = call("/auth/invite", admin)["code"]
    user = call("/auth/register", body={"username":"qa_file_"+uuid.uuid4().hex[:8],"password":uuid.uuid4().hex,"invite_code":invite})["access_token"]
    chats = []
    peer = None
    try:
        for i in range(2):
            chats.append(call("/chats/group", user, body={"name":f"file lifetime {i}","member_ids":[]}, expected=201)["id"])
        shared = upload(user)
        shared_path = file_path(await blob_info(shared))
        assert shared_path.is_file()
        messages = [call(f"/chats/{cid}/messages",user,body={"media_id":shared["id"]},expected=201)["id"] for cid in chats]
        call(f"/chats/{chats[0]}/messages/{messages[0]}",user,"DELETE",expected=204)
        assert shared_path.is_file(), "Other chat still references the file"
        call(f"/chats/{chats[1]}",user,"DELETE",expected=204)
        chats.pop()
        assert not shared_path.exists(), "Last deletion must physically unlink the file"

        # Distinct uploads with the same original bytes share a physical
        # blob, while their logical URLs and lifetimes stay independent.
        recent, abandoned = await asyncio.gather(
            asyncio.to_thread(upload, user, b"dedup lifetime", "recent.txt"),
            asyncio.to_thread(upload, user, b"dedup lifetime", "abandoned.txt", os.getenv("SECOND_BASE_URL")),
        )
        live = upload(user, b"dedup lifetime", "live.txt")
        legacy = upload(user, b"separate soft deletion", "soft-deleted.txt")
        rows = [await blob_info(item) for item in (recent, abandoned, live, legacy)]
        assert len({item["id"] for item in (recent, abandoned, live, legacy)}) == 4
        assert rows[0].id == rows[1].id == rows[2].id != rows[3].id
        assert rows[0].raw_sha256 == rows[0].output_sha256 == hashlib.sha256(b"dedup lifetime").hexdigest()
        assert rows[0].size == len(b"dedup lifetime")
        assert file_path(rows[0]).read_bytes() == b"dedup lifetime"
        assert not (Path(settings.MEDIA_DIR) / recent["url"].removeprefix("/media/")).exists()
        invite = call("/auth/invite", admin)["code"]
        peer = call("/auth/register", body={"username":"qa_file_peer_"+uuid.uuid4().hex[:8],
                                           "password":uuid.uuid4().hex,"invite_code":invite})["access_token"]
        foreign = upload(peer, b"dedup lifetime", "peer.txt")
        foreign_row = await blob_info(foreign)
        assert foreign_row.raw_sha256 == rows[0].raw_sha256
        assert foreign_row.id != rows[0].id and foreign_row.path != rows[0].path
        assert file_path(foreign_row).read_bytes() == b"dedup lifetime"
        for item in (live, legacy):
            message = call(f"/chats/{chats[0]}/messages",user,body={"media_id":item["id"]},expected=201)
            item["message_id"] = message["id"]
        async with AsyncSessionLocal() as db:
            age = datetime.now(timezone.utc)-timedelta(days=2)
            await db.execute(update(MediaFile).where(MediaFile.id.in_([abandoned["id"],live["id"]])).values(created_at=age))
            await db.execute(update(ChatMessage).where(ChatMessage.id==legacy["message_id"]).values(is_deleted=True))
            await db.commit()
            assert await MediaService(db).cleanup_old_files() >= 1
            remaining = set(await db.scalars(select(MediaFile.id).where(MediaFile.id.in_([recent["id"],abandoned["id"],live["id"],legacy["id"]]))))
            assert remaining == {recent["id"],live["id"]}, remaining
        assert not file_path(rows[3]).exists(), "Unreferenced distinct blob removed"
        assert file_path(rows[0]).is_file(), "Live and recent logical references survive"
        # Create a genuine pre-migration legacy row and verify compatibility.
        me = call("/users/me", user, "GET")
        legacy_url = "/media/2025/01/01/" + uuid.uuid4().hex + ".bin"
        old_path = Path(settings.MEDIA_DIR) / legacy_url.removeprefix("/media/")
        old_path.parent.mkdir(parents=True, exist_ok=True)
        old_path.write_bytes(b"legacy bytes")
        async with AsyncSessionLocal() as db:
            db.add(MediaFile(uploader_id=me["id"], path=legacy_url, original_name="legacy.txt", size=12))
            await db.commit()
        req = urllib.request.Request(os.environ.get("BASE_URL", "http://127.0.0.1:8000/api/v1")+legacy_url,
                                     headers={"Authorization":"Bearer "+user})
        with urllib.request.urlopen(req,timeout=10) as response:
            assert response.read() == b"legacy bytes"
        assert file_path(rows[0]).is_file()
        print("PASS: physical deletion, shared references, abandoned/legacy cleanup and live retention")
    finally:
        for cid in chats:
            call(f"/chats/{cid}",user,"DELETE",expected=204)
        call("/users/me",user,"DELETE",expected=204)
        if "rows" in locals():
            assert not file_path(rows[0]).exists(), "Account deletion removes last physical reference"
        if peer is not None:
            if "foreign_row" in locals():
                assert file_path(foreign_row).is_file(), "Other account's blob survives"
            call("/users/me",peer,"DELETE",expected=204)
            if "foreign_row" in locals():
                assert not file_path(foreign_row).exists()
        if "old_path" in locals():
            assert not old_path.exists(), "Legacy file removed with account"
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
