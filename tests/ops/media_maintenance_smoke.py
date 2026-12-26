"""Real, controlled quarantine lifecycle on a disposable loopback stack only."""
import asyncio
import os
from pathlib import Path
import time
from urllib.parse import urlparse
import uuid

import httpx
from sqlalchemy import delete

if os.environ.get("MESSENGER_MAINTENANCE_SMOKE") != "1":
    raise SystemExit("Disposable test stack only")
for key, default_port in (("BASE_URL",8000),("DATABASE_URL",5432)):
    endpoint = urlparse(os.environ[key])
    if endpoint.hostname != "127.0.0.1" or endpoint.port in (None,default_port,80,443):
        raise SystemExit("Use isolated non-default loopback ports")
from app.core.config import settings  # noqa: E402
from app.core.database import AsyncSessionLocal, engine  # noqa: E402
from app.core.redis_client import get_redis, close_redis  # noqa: E402
from app.models import MediaFile  # noqa: E402
from app.services.media_maintenance_service import CONSUME  # noqa: E402
from app.services.session_store import refresh_key, version_key  # noqa: E402


async def main():
    root=Path(settings.MEDIA_DIR)
    relative=Path("blobs/2025/01/01/"+uuid.uuid4().hex+".bin")
    source=root/relative
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(b"synthetic orphan file")
    old=time.time()-2*86400
    os.utime(source,(old,old))
    redis=get_redis()
    password=os.environ["ADMIN_PASSWORD"]
    async with httpx.AsyncClient(base_url=os.environ["BASE_URL"],timeout=20) as api:
        async def login():
            res=await api.post("/auth/login",json={"username":"admin","password":password})
            return {"Authorization":"Bearer "+res.raise_for_status().json()["access_token"]}
        a,b=await login(),await login()
        uid=(await api.get("/users/me",headers=a)).raise_for_status().json()["id"]
        preview_rate=f"admin:media-maintenance:preview:{uid}"
        execute_rate=f"admin:media-maintenance:execute:{uid}"
        async def reset_test_counters():
            # The disposable stack only; this deliberately exercises many
            # destructive operations on one fixture without waiting 5 minutes.
            await redis.delete(preview_rate,execute_rate,"admin:storage:diagnostic:all")
        async def preview(action):
            response=await api.post("/admin/storage/orphan-preview",headers=a,json={"action":action})
            data=response.raise_for_status().json()
            assert data["count"]==1 and data["ticket"] and not data["partial"],data
            return {"action":action,"ticket":data["ticket"],"confirm":True,"password":password}
        async def execute(body,headers=a,worker=api):
            return await worker.post("/admin/storage/orphan-execute",headers=headers,json=body)
        quarantine_root=root/".orphaned"
        try:
            await reset_test_counters()
            body=await preview("quarantine")
            assert (await execute(body,headers=b)).status_code==410
            assert (await execute({**body,"password":"wrong-fixture-pass"})).status_code==400
            async with httpx.AsyncClient(base_url=os.getenv("SECOND_BASE_URL") or os.environ["BASE_URL"],timeout=20) as second:
                one,two=await asyncio.gather(execute(body),execute(body,worker=second))
            assert sorted([one.status_code,two.status_code]) in ([200,409],[200,410]), (one.status_code,two.status_code)
            result=(one if one.status_code==200 else two).json()
            assert result["processed"]==1 and result["processed_bytes"]==len(b"synthetic orphan file")
            assert (await execute(body)).status_code==410
            potential=list(quarantine_root.glob("*/"+relative.as_posix()))
            assert len(potential)==1
            quarantined=potential[0]
            assert not source.exists() and quarantined.read_bytes()==b"synthetic orphan file"
            assert quarantined.stat().st_nlink==1

            await reset_test_counters()
            result=(await execute(await preview("restore"))).raise_for_status().json()
            assert result["processed"]==1 and source.read_bytes()==b"synthetic orphan file"
            assert not quarantined.exists()
            result=(await execute(await preview("quarantine"))).raise_for_status().json()
            assert result["processed"]==1
            quarantined=list(quarantine_root.glob("*/"+relative.as_posix()))[0]
            batch=quarantine_root/quarantined.relative_to(quarantine_root).parts[0]
            older=quarantine_root/str(int(time.time())-9*86400)
            batch.rename(older)
            quarantined=older/relative

            body=await preview("purge")
            # Insert a real legacy reference AFTER preview. The under-lock
            # reference recheck must prevent the now-associated file's purge.
            async with AsyncSessionLocal() as db:
                row=MediaFile(uploader_id=uid,path="/media/"+relative.as_posix(),original_name="reference.txt",size=len(b"synthetic orphan file"))
                db.add(row)
                await db.flush()
                row_id=row.id
                await db.commit()
            try:
                result=(await execute(body)).raise_for_status().json()
                assert result["protected"]==1 and quarantined.is_file()
            finally:
                async with AsyncSessionLocal() as db:
                    await db.execute(delete(MediaFile).where(MediaFile.id==row_id))
                    await db.commit()
            result=(await execute(await preview("purge"))).raise_for_status().json()
            assert result["processed"]==1 and not quarantined.exists()
            # Prove the actual atomic Lua session-generation condition without
            # revoking or changing a real fixture session.
            fake_id=2147483000
            fake_sid=uuid.uuid4().hex
            key=f"qa:maintenance:{uuid.uuid4().hex}"
            keys=(key,refresh_key(fake_id,fake_sid),version_key(fake_id))
            try:
                await redis.mset({key:"payload",keys[1]:"1",keys[2]:"2"})
                assert await redis.eval(CONSUME,3,*keys,"payload")==-1
                assert await redis.get(key)=="payload"
                await redis.set(keys[1],"2")
                assert await redis.eval(CONSUME,3,*keys,"payload")==1
                assert await redis.eval(CONSUME,3,*keys,"payload")==0
            finally:
                await redis.delete(*keys)
            print("PASS: real atomic quarantine/restore/purge; session-bound ticket, exactly one concurrent execute, new DB reference protected, session-generation CAS")
        finally:
            source.unlink(missing_ok=True)
            for path in quarantine_root.glob("*/"+relative.as_posix()):
                path.unlink(missing_ok=True)
            await reset_test_counters()
            await engine.dispose()
            await close_redis()


if __name__ == "__main__":
    asyncio.run(main())
