import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis_client import get_redis
from app.services.media_policy import max_upload_mb
from app.repositories.media_repo import MediaRepository
from app.core.media_types import FILE_EXTENSION
from app.services.attachment import attachment_name, check_file_content
from app.services.image_processing import IMAGE_EXECUTOR, process_image_sync, read_image
from app.services.file_cleanup import commit_upload, enforce_media_quota, remove_files, reserve_upload

logger = logging.getLogger(__name__)


class MediaService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = MediaRepository(db)
        self.media_dir = Path(settings.MEDIA_DIR)

    async def _get_settings_bulk(
        self,
        keys_defaults: dict[str, int],
    ) -> dict[str, int]:
        """Один mget вместо N последовательных get."""
        keys = list(keys_defaults.keys())
        try:
            values = await get_redis().mget(*[f"admin:media:{k}" for k in keys])
            return {
                k: (int(v) if v else keys_defaults[k]) for k, v in zip(keys, values)
            }
        except Exception as e:
            logger.warning("Redis unavailable for bulk settings (%s)", type(e).__name__)
            return dict(keys_defaults)

    async def upload(self, user_id: int, file: UploadFile) -> dict:
        content, mime_type = await read_image(file, await max_upload_mb(get_redis()))
        # One MGET for the actual active image settings.
        _s = await self._get_settings_bulk(
            {
                "max_size": settings.MEDIA_MAX_SIZE,
                "quality": settings.MEDIA_QUALITY,
            }
        )
        max_size = _s["max_size"]
        quality = _s["quality"]

        try:
            loop = asyncio.get_running_loop()
            processed_content, ext = await loop.run_in_executor(
                IMAGE_EXECUTOR,
                process_image_sync,
                content,
                mime_type,
                max_size,
                quality,
            )
        except Exception as e:
            logger.warning("Image processing rejected (%s)", type(e).__name__)
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid image") from None

        return await self._store(user_id, processed_content, ext, (file.filename or "unknown")[:256])

    async def upload_file(self, user_id: int, file: UploadFile) -> dict:
        name = attachment_name(file.filename or "")
        max_mb = await max_upload_mb(get_redis())
        limit = max_mb * 1024**2
        content = await file.read(limit + 1)
        if len(content) > limit:
            raise HTTPException(413, f"File too large. Max {max_mb}MB")
        if not await asyncio.to_thread(check_file_content, content, Path(name).suffix.lower()):
            raise HTTPException(415, "Attachment contents do not match a supported format")
        return await self._store(user_id, content, FILE_EXTENSION, name)

    async def _store(self, user_id: int, processed_content: bytes, ext: str, original_name: str) -> dict:
        # Storage quotas, locking, disk-space check and cleanup are shared.
        date_path = datetime.now().strftime("%Y/%m/%d")
        target_dir = self.media_dir / date_path
        target_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid.uuid4().hex}{ext}"
        file_path = target_dir / filename

        # В БД и API — с /media
        relative_path = f"/media/{date_path}/{filename}"

        await reserve_upload(self.db, target_dir, len(processed_content))
        await enforce_media_quota(self.repo, len(processed_content), user_id)

        media = await self.repo.create(
            uploader_id=user_id,
            path=relative_path,
            original_name=original_name,
            size=len(processed_content),
        )

        await commit_upload(self.db, file_path, processed_content)

        return {
            "id": media.id,
            "url": relative_path,
            "original_name": media.original_name,
            "size": media.size,
        }

    async def cleanup_old_files(self) -> int:
        # Each worker starts a scheduler. Only one may run cleanup at a time.
        locked = await self.db.scalar(
            select(func.pg_try_advisory_xact_lock(0x4D534743))
        )
        if not locked:
            return 0
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=settings.MEDIA_TTL_DAYS)
        abandoned_cutoff = now - timedelta(hours=settings.MEDIA_UNATTACHED_TTL_HOURS)
        paths = await self.repo.prune_expired(cutoff, abandoned_cutoff)

        await self.db.commit()
        await remove_files(paths)
        return len(paths)
