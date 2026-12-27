"""Filesystem tests touch only temporary fixtures, never application media."""
import asyncio
import errno
import os
from pathlib import Path
from unittest.mock import patch

from app.services.media_maintenance_service import wait_for_filesystem
from app.services.media_orphan_scan import DAY, discover
from app.services.media_quarantine import apply_batch, preview_batch, rename_noreplace


NOW = 1800000000
RELATIVE = Path("blobs/2026/01/01/"+ "a"*32 + ".bin")


def fixture(root, relative=RELATIVE):
    path = root / relative
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b"synthetic file")
    os.utime(path, (NOW-2*DAY,NOW-2*DAY))
    return path


def preview(root, action, known=None, now=NOW):
    scope = "normal" if action=="quarantine" else "quarantine"
    scan=discover(root,scope=scope,now=now)
    candidates, partial=preview_batch(scan,known or set(),action)
    assert not partial
    return scan,candidates


def execute(root, scan, candidates, action, known=None, now=NOW):
    return apply_batch(root,candidates,known or set(),action,
                       expected_root=(scan.root_dev,scan.root_ino),now=now)


def test_atomic_quarantine_restore_purge_and_reference_recheck(tmp_path):
    root=tmp_path/"media"
    source=fixture(root)
    scan,candidates=preview(root,"quarantine")
    assert len(candidates)==1
    assert execute(root,scan,candidates,"quarantine",{source.name})["protected"]==1
    assert source.is_file()
    result=execute(root,scan,candidates,"quarantine")
    assert result["processed"]==1 and result["processed_bytes"]==14
    target=root/".orphaned"/str(NOW)/RELATIVE
    assert not source.exists() and target.read_bytes()==b"synthetic file"
    assert target.stat().st_nlink==1

    assert not preview(root,"purge",now=NOW+6*DAY)[1]
    assert not preview(root,"purge",{target.name},now=NOW+8*DAY)[1]
    restore,items=preview(root,"restore",{target.name})
    assert execute(root,restore,items,"restore",{target.name})["processed"]==1
    assert source.is_file() and not target.exists()
    os.utime(source,(NOW-2*DAY,NOW-2*DAY))
    scan,candidates=preview(root,"quarantine")
    assert execute(root,scan,candidates,"quarantine")["processed"]==1
    purge,items=preview(root,"purge",now=NOW+8*DAY)
    assert len(items)==1
    assert execute(root,purge,items,"purge",{target.name},now=NOW+8*DAY)["protected"]==1
    assert execute(root,purge,items,"purge",now=NOW+8*DAY)["processed"]==1
    assert not source.exists() and not target.exists()


def test_stale_inode_destination_root_and_symlinks(tmp_path):
    root=tmp_path/"media"
    source=fixture(root)
    scan,candidates=preview(root,"quarantine")
    source.write_bytes(b"changed")
    assert execute(root,scan,candidates,"quarantine")["changed"]==1
    assert source.read_bytes()==b"changed"
    source=fixture(root)
    scan,candidates=preview(root,"quarantine")
    target=fixture(root,Path(".orphaned")/str(NOW)/RELATIVE)
    target.write_bytes(b"do not overwrite")
    assert execute(root,scan,candidates,"quarantine")["conflicts"]==1
    assert target.read_bytes()==b"do not overwrite" and source.is_file()
    target.unlink()
    parent=target.parent
    parent.rmdir()
    outside=tmp_path/"outside"
    outside.mkdir()
    parent.symlink_to(outside,target_is_directory=True)
    assert execute(root,scan,candidates,"quarantine")["changed"]==1
    assert source.is_file() and not list(outside.iterdir())
    parent.unlink()
    # Hard link after preview changes ctime and link count; no mutation.
    link=tmp_path/"outside-link"
    os.link(source,link)
    assert execute(root,scan,candidates,"quarantine")["changed"]==1
    link.unlink()
    scan,candidates=preview(root,"quarantine")
    stolen=tmp_path/"renamed-root"
    root.rename(stolen)
    other=fixture(root)
    assert execute(root,scan,candidates,"quarantine")["changed"]==1
    assert other.is_file() and (stolen/RELATIVE).is_file()


def test_unsupported_atomic_move_and_uncertain_post_check(tmp_path):
    root=tmp_path/"media"
    source=fixture(root)
    scan,candidates=preview(root,"quarantine")
    with patch("app.services.media_quarantine.rename_noreplace",side_effect=OSError(errno.ENOSYS,"unsupported")):
        result=execute(root,scan,candidates,"quarantine")
    assert result["unsupported"]==1 and source.is_file()
    preserved=tmp_path/"preserved"
    def moved_then_changed(src_fd,src,dst_fd,dst):
        rename_noreplace(src_fd,src,dst_fd,dst)
        # Simulate a local filesystem change immediately after the atomic
        # operation; service must not delete/overwrite a recovery location.
        os.rename(dst,preserved,src_dir_fd=dst_fd)
    with patch("app.services.media_quarantine.rename_noreplace",side_effect=moved_then_changed):
        result=execute(root,scan,candidates,"quarantine")
    assert result["needs_reconciliation"]==1 and result["processed"]==0
    assert preserved.read_bytes()==b"synthetic file"


def test_repeated_cancellation_waits_for_worker_completion():
    async def exercise():
        release=asyncio.Event()
        async def worker():
            await release.wait()
            return "done"
        task=asyncio.create_task(wait_for_filesystem(asyncio.create_task(worker())))
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Cancellation not propagated")
    asyncio.run(exercise())


def test_execute_reauth_races_do_not_consume_ticket_or_touch_files(tmp_path):
    import json
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    import pytest
    from fastapi import HTTPException
    from app.core.config import settings
    from app.services.media_maintenance_service import MediaMaintenanceService
    from app.services.media_quarantine import serialize_candidate

    source=fixture(tmp_path/"media")
    scan,items=preview(source.parents[4],"quarantine")
    raw=json.dumps({"user_id":1,"sid":"session-1","action":"quarantine","partial":False,
                    "root":[scan.root_dev,scan.root_ino],"entries":[serialize_candidate(item) for item in items]})

    async def exercise():
        for scenario,code in (("busy",409),("password changed",403),("revoked",401)):
            db,redis=AsyncMock(),AsyncMock()
            redis.get.return_value=raw
            redis.eval.return_value=-1
            owner=SimpleNamespace(username=settings.ADMIN_USERNAME,is_active=True,is_bot=False,factor_session_epoch=0,
                                  password_hash="new hash" if scenario=="password changed" else "old hash", auth_epoch=7)
            preflight=SimpleNamespace(username=settings.ADMIN_USERNAME,is_active=True,is_bot=False,factor_session_epoch=0,password_hash="old hash",auth_epoch=7)
            db.scalar.side_effect=["old hash",preflight,scenario!="busy",owner]
            with (
                patch("app.services.media_maintenance_service.rate_limit",AsyncMock()),
                patch("app.services.media_maintenance_service._verify_password",Mock(return_value=True)),
                patch("app.services.media_maintenance_service.session_active",AsyncMock(return_value=True)),
                patch("app.services.media_maintenance_service.require_fresh_factor",AsyncMock(return_value=False)),
                patch("app.services.media_maintenance_service.MediaReferenceRepository.known_basenames",AsyncMock(return_value=set())),
                patch("app.services.media_maintenance_service.apply_batch") as mutate,
            ):
                with pytest.raises(HTTPException) as error:
                    await MediaMaintenanceService(db,redis).execute(1,"session-1","quarantine","A"*43,"correct")
                assert error.value.status_code==code
                mutate.assert_not_called()
                if scenario!="revoked":
                    redis.eval.assert_not_awaited()
                else:
                    redis.eval.assert_awaited_once()
                assert source.is_file()
    asyncio.run(exercise())
