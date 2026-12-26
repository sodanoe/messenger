"""Disposable loopback proof of real physical orphan and retention reporting."""
import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from urllib.parse import urlparse
import uuid

import httpx
from sqlalchemy import select, update

if os.environ.get("MESSENGER_DIAGNOSTICS_SMOKE") != "1":
    raise SystemExit("Disposable test stack only")
for key, default_port in (("BASE_URL",8000),("DATABASE_URL",5432)):
    endpoint = urlparse(os.environ[key])
    if endpoint.hostname != "127.0.0.1" or endpoint.port in (None,default_port,80,443):
        raise SystemExit("Use isolated non-default loopback ports")
from app.core.config import settings  # noqa: E402
from app.core.database import AsyncSessionLocal, engine  # noqa: E402
from app.models import MediaBlob, MediaFile  # noqa: E402


async def main():
    # Let the initial scheduled retention sweep of the disposable workers
    # run before we deliberately backdate synthetic records for the report.
    await asyncio.sleep(11)
    root = Path(settings.MEDIA_DIR)
    async with httpx.AsyncClient(base_url=os.environ["BASE_URL"],timeout=15) as api:
        token=(await api.post("/auth/login",json={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})).raise_for_status().json()["access_token"]
        admin={"Authorization":"Bearer "+token}
        invite=(await api.post("/auth/invite",headers=admin)).raise_for_status().json()["code"]
        user_token=(await api.post("/auth/register",json={"username":"diagnostic_"+uuid.uuid4().hex[:8],
            "password":uuid.uuid4().hex,"invite_code":invite})).raise_for_status().json()["access_token"]
        user={"Authorization":"Bearer "+user_token}
        paths=[]
        chat=None
        old = datetime.now(timezone.utc)-timedelta(days=settings.MEDIA_TTL_DAYS+1)
        try:
            baseline=(await api.get("/admin/storage/orphan-report",headers=admin)).raise_for_status().json()
            assert not baseline["partial"]
            def synthetic(relative,data):
                path=root/relative
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data)
                os.utime(path, (old.timestamp(), old.timestamp()))
                paths.append(path)
                return path
            orphan=synthetic("blobs/2025/01/01/"+uuid.uuid4().hex+".bin",b"isolated orphan")
            batch=int(datetime.now(timezone.utc).timestamp())-8*86400
            quarantined=synthetic(f".orphaned/{batch}/2025/01/01/"+uuid.uuid4().hex+".jpg",b"old quarantine")
            known=(await api.post("/media/files",headers=user,files={"file":("known.txt",b"stored blob","text/plain")})).raise_for_status().json()
            pending=(await api.post("/media/files",headers=user,files={"file":("pending.txt",b"abandoned draft","text/plain")})).raise_for_status().json()
            chat=(await api.post("/chats/group",headers=user,json={"name":"Diagnostic proof","member_ids":[]})).raise_for_status().json()["id"]
            (await api.post(f"/chats/{chat}/messages",headers=user,json={"media_id":known["id"]})).raise_for_status()
            async with AsyncSessionLocal() as db:
                blob=await db.scalar(select(MediaBlob).join(MediaFile,MediaFile.blob_id==MediaBlob.id).where(MediaFile.id==known["id"]))
                known_path=root/blob.path.removeprefix("/media/")
                os.utime(known_path,(old.timestamp(),old.timestamp()))
                await db.execute(update(MediaFile).where(MediaFile.id.in_([known["id"],pending["id"]])).values(created_at=old))
                await db.commit()
            report=(await api.get("/admin/storage/orphan-report",headers=admin)).raise_for_status().json()
            assert not report["partial"]
            assert report["orphan_files"]==baseline["orphan_files"]+1
            assert report["orphan_bytes"]==baseline["orphan_bytes"]+len(b"isolated orphan")
            assert report["purge_eligible_files"]==baseline["purge_eligible_files"]+1
            assert report["expired_live_count"]==baseline["expired_live_count"]+1
            assert report["inactive_eligible_count"]==baseline["inactive_eligible_count"]+1
            assert all(p.is_file() for p in (orphan,quarantined,known_path))
            assert (await api.get(known["url"],headers=user)).content==b"stored blob"
            print("PASS: real orphan and quarantine aggregates, live blob protection, separate expired/abandoned counts, no files deleted")
        finally:
            for path in paths:
                path.unlink(missing_ok=True)
            if chat is not None:
                await api.delete(f"/chats/{chat}",headers=user)
            await api.delete("/users/me",headers=user)
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
