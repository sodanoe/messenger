"""Upload coordination and best-effort file deletion."""

import asyncio
import logging
import os
import shutil
from collections.abc import Iterable
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.repositories.media_repo import MediaRepository

logger = logging.getLogger(__name__)


def _unlink_files(root: Path, paths: list[Path]) -> None:
    root = root.resolve()
    for path in paths:
        try:
            # Resolve the parent, but never follow a symlink at the final name.
            if not path.parent.resolve().is_relative_to(root) or path.name in (
                "",
                ".",
                "..",
            ):
                logger.warning("Skipped invalid media path %r", str(path))
                continue
            path.unlink(missing_ok=True)
        except (OSError, RuntimeError, ValueError):
            logger.exception("Could not remove media file %r", str(path))


async def remove_files(paths: Iterable[str | Path]) -> None:
    """Strings are stored /media/ URLs. Path objects are local emoji paths."""
    root = Path(settings.MEDIA_DIR)
    files = []
    for path in paths:
        if isinstance(path, Path):
            files.append(path)
        elif path.startswith("/media/"):
            files.append(root / path.removeprefix("/media/"))
        else:
            logger.warning("Skipped invalid media URL %r", path)
    if files:
        await asyncio.to_thread(_unlink_files, root, files)


# Shared with the TTL job and orphan_media. Held until commit/rollback.
async def lock_media_storage(db) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(0x4D534743)))


async def check_disk_space(directory: Path, size: int) -> None:
    usage = await asyncio.to_thread(shutil.disk_usage, directory)
    if usage.free < size + settings.MEDIA_MIN_FREE_MB * 1024**2:
        raise HTTPException(507, "Insufficient free space")


async def reserve_upload(db, directory: Path, size: int) -> None:
    await lock_media_storage(db)
    await check_disk_space(directory, size)


async def enforce_media_quota(repo: MediaRepository, size: int, user_id: int | None = None, *, physical_size: int | None = None) -> None:
    """Physical global quota, logical per-account quota; caller holds upload lock."""
    physical_size = size if physical_size is None else physical_size
    if physical_size and await repo.get_total_size() + physical_size > settings.MEDIA_STORAGE_LIMIT_MB * 1024**2:
        raise HTTPException(507, "Attachment storage full")
    if user_id is not None and settings.MEDIA_USER_LIMIT_MB and (
        await repo.get_total_size(user_id) + size > settings.MEDIA_USER_LIMIT_MB * 1024**2
    ):
        raise HTTPException(413, "Attachment quota exceeded")


def _write_new(path: Path, data: bytes) -> None:
    # Never replace or unlink an existing file, even on a name collision.
    stream = path.open("xb")
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


async def commit_upload(db, path: Path, data: bytes) -> None:
    """Call after flushing metadata. On uncertain COMMIT preserve the file."""
    await asyncio.to_thread(_write_new, path, data)
    try:
        await db.commit()
    except IntegrityError:
        # A rejected constraint is definitive, unlike a broken connection.
        await remove_files([path])
        raise
    except BaseException:
        logger.error("Upload commit outcome unknown. Run orphan_media report")
        raise
