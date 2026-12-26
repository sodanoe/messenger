"""Optional raster poster produced by the uploader, not a server video decoder."""
import asyncio
import io
import re
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import MediaBlob, MediaFile, VideoPoster
from app.repositories.media_access_repo import MediaAccessRepository
from app.repositories.media_blob_repo import MediaBlobRepository
from app.repositories.media_repo import MediaRepository
from app.services.file_cleanup import check_disk_space, enforce_media_quota, lock_media_storage
from app.services.image_processing import IMAGE_EXECUTOR
from app.services.media_access_service import MediaAccessService

MAX_POSTER_BYTES = 65536
MAX_VIDEO_BYTES = 20 * 1024**2
MAX_POSTER_EDGE = 320
VIDEO_PATH = re.compile(r"\d{4}/\d{2}/\d{2}/[a-f0-9]{32}\.bin")
VIDEO_SUFFIXES = {".mp4", ".webm"}


def normalize_poster(raw: bytes) -> bytes:
    if not raw.startswith(b"\xff\xd8\xff") or len(raw) > MAX_POSTER_BYTES:
        raise ValueError("Invalid poster")
    with Image.open(io.BytesIO(raw), formats=("JPEG",)) as image:
        if not (1 <= image.width <= MAX_POSTER_EDGE and 1 <= image.height <= MAX_POSTER_EDGE):
            raise ValueError("Invalid poster dimensions")
        # Decode and re-encode one bounded raster without EXIF or other metadata.
        image.load()
        out = io.BytesIO()
        image.convert("RGB").save(out, format="JPEG", quality=78, optimize=True)
        data = out.getvalue()
    if not data or len(data) > MAX_POSTER_BYTES:
        raise ValueError("Poster too large")
    return data


class VideoPosterService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _authorize(self, path: str, user_id: int):
        if not VIDEO_PATH.fullmatch(path):
            raise HTTPException(404)
        media = await MediaAccessService(self.db).authorize(path, user_id)
        if (media.blob_id is None or not media.filename or Path(media.filename).suffix.lower() not in VIDEO_SUFFIXES
                or not 1 <= media.file_stat.st_size <= MAX_VIDEO_BYTES):
            raise HTTPException(404)
        return media

    async def get(self, path: str, user_id: int) -> bytes:
        media = await self._authorize(path, user_id)
        data = await self.db.scalar(select(VideoPoster.image).where(VideoPoster.blob_id == media.blob_id))
        await self.db.rollback()
        if data is None:
            raise HTTPException(404)
        return data

    async def put(self, path: str, user_id: int, file: UploadFile) -> None:
        media = await self._authorize(path, user_id)
        if media.uploader_id != user_id:
            raise HTTPException(404)
        # Repeated owner requests do not rewrite or re-encode an existing poster.
        existing = await self.db.scalar(select(VideoPoster.blob_id).where(VideoPoster.blob_id == media.blob_id))
        await self.db.rollback()
        if existing is not None:
            return

        raw = await file.read(MAX_POSTER_BYTES + 1)
        if len(raw) > MAX_POSTER_BYTES:
            raise HTTPException(413, "Video poster too large")
        try:
            normalized = await asyncio.get_running_loop().run_in_executor(IMAGE_EXECUTOR, normalize_poster, raw)
        except Exception:
            raise HTTPException(415, "Invalid video poster") from None

        # Same storage/user/logical/blob lock ordering as upload and TTL.
        # Recheck the exact logical path's ACL after waiting for the lock.
        await lock_media_storage(self.db)
        if not await MediaBlobRepository(self.db).lock_active_owner(user_id):
            raise HTTPException(404)
        source = await self.db.scalar(select(MediaFile.id).where(
            MediaFile.path == "/media/" + path,
            MediaFile.uploader_id == user_id,
            MediaFile.blob_id == media.blob_id,
        ).with_for_update(read=True))
        allowed = await MediaAccessRepository(self.db).lookup(path, user_id, True)
        if source is None or not allowed or allowed[2] != media.blob_id or allowed[3] != user_id:
            raise HTTPException(404)
        blob = await self.db.scalar(select(MediaBlob).where(
            MediaBlob.id == media.blob_id, MediaBlob.owner_id == user_id,
        ).with_for_update())
        if blob is None or not 1 <= blob.size <= MAX_VIDEO_BYTES:
            raise HTTPException(404)
        if len(normalized) > blob.size:
            raise HTTPException(413, "Video poster too large")
        if await self.db.scalar(select(VideoPoster.blob_id).where(VideoPoster.blob_id == blob.id)) is not None:
            await self.db.rollback()
            return
        await check_disk_space(Path(settings.MEDIA_DIR), 2 * len(normalized))
        await enforce_media_quota(MediaRepository(self.db), len(normalized), user_id)
        self.db.add(VideoPoster(blob_id=blob.id, image=normalized))
        await self.db.commit()
