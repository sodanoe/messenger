import asyncio
import logging
import hashlib
import json
import stat
import uuid
from dataclasses import dataclass
from importlib.metadata import version
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis_client import get_redis
from app.core.rate_limit import rate_limit
from app.schemas.storage import MediaReuseRequest
from app.services.media_policy import max_upload_mb
from app.repositories.media_repo import MediaRepository
from app.repositories.media_blob_repo import MediaBlobRepository
from app.models.media_blob import MediaBlob
from app.core.media_types import FILE_EXTENSION
from app.services.attachment import attachment_name, check_file_content
from app.services.image_processing import AnimationLimitError, GIF_LIMIT_DETAIL, IMAGE_EXECUTOR, process_image_sync, read_image
from app.services.file_cleanup import check_disk_space, commit_upload, enforce_media_quota, lock_media_storage, remove_files

logger = logging.getLogger(__name__)

# Bump this when the encoder, decoder validation or transform contract changes.
IMAGE_PROFILE_VERSION = 1
IMAGE_ENGINE = (version("pillow"), version("pillow_heif"))
FILE_PROFILE_VERSION = 1


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def profile_digest(*fields) -> str:
    return digest(json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode())


@dataclass(frozen=True)
class Fingerprint:
    raw_sha256: str
    raw_size: int
    profile: str



class MediaService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = MediaRepository(db)
        self.blobs = MediaBlobRepository(db)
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

    async def _image_settings(self) -> tuple[int, int]:
        values = await self._get_settings_bulk(
            {"max_size": settings.MEDIA_MAX_SIZE, "quality": settings.MEDIA_QUALITY}
        )
        return values["max_size"], values["quality"]

    @staticmethod
    def _image_profile(mime_type: str, max_size: int, quality: int) -> str:
        return profile_digest("image", IMAGE_PROFILE_VERSION, IMAGE_ENGINE, mime_type, max_size, quality)

    async def upload(self, user_id: int, file: UploadFile) -> dict:
        content, mime_type = await read_image(file, await max_upload_mb(get_redis()))
        max_size, quality = await self._image_settings()
        fingerprint = Fingerprint(
            await asyncio.to_thread(digest, content), len(content),
            self._image_profile(mime_type, max_size, quality),
        )
        original_name = (file.filename or "unknown")[:256]

        # A known upload may avoid the expensive raster transform. Release the
        # preliminary read transaction before taking the shared storage lock;
        # repeat the lookup under lock rather than trusting a stale object.
        known = await self.blobs.find(user_id, fingerprint.raw_sha256, fingerprint.profile)
        await self.db.rollback()
        if known is not None:
            reused = await self._reuse(user_id, fingerprint, original_name)
            if reused is not None:
                return reused
            await self.db.rollback()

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
        except AnimationLimitError:
            logger.warning("Image processing rejected (AnimationLimitError)")
            raise HTTPException(status.HTTP_400_BAD_REQUEST, GIF_LIMIT_DETAIL) from None
        except Exception as e:
            logger.warning("Image processing rejected (%s)", type(e).__name__)
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid image") from None

        return await self._store(user_id, fingerprint, processed_content, ext, original_name)

    async def upload_file(self, user_id: int, file: UploadFile) -> dict:
        name = attachment_name(file.filename or "")
        max_mb = await max_upload_mb(get_redis())
        limit = max_mb * 1024**2
        content = await file.read(limit + 1)
        if len(content) > limit:
            raise HTTPException(413, f"File too large. Max {max_mb}MB")
        suffix = Path(name).suffix.lower()
        if not await asyncio.to_thread(check_file_content, content, suffix):
            raise HTTPException(415, "Attachment contents do not match a supported format")
        fingerprint = Fingerprint(
            await asyncio.to_thread(digest, content), len(content),
            profile_digest("file", FILE_PROFILE_VERSION, suffix),
        )
        return await self._store(user_id, fingerprint, content, FILE_EXTENSION, name)

    async def preflight_reuse(self, user_id: int, data: MediaReuseRequest) -> dict | None:
        max_mb = await max_upload_mb(get_redis())
        if data.raw_size > max_mb * 1024**2:
            raise HTTPException(413, f"File too large. Max {max_mb}MB")
        if data.kind == "image":
            max_size, quality = await self._image_settings()
            profile = self._image_profile(data.image_mime, max_size, quality)
            original_name = (data.original_name or "unknown")[:256]
        else:
            original_name = attachment_name(data.original_name)
            profile = profile_digest("file", FILE_PROFILE_VERSION, Path(original_name).suffix.lower())
        fingerprint = Fingerprint(data.raw_sha256, data.raw_size, profile)

        # Unknown hashes are the common first-upload case. Do not serialize
        # misses behind the storage lock held by another account's upload.
        preliminary = await self.blobs.find(user_id, fingerprint.raw_sha256, fingerprint.profile)
        possible = preliminary is not None and preliminary.raw_size == data.raw_size
        await self.db.rollback()
        if not possible:
            return None

        await self._lock_owner(user_id)
        blob = await self.blobs.find(user_id, fingerprint.raw_sha256, fingerprint.profile)
        # A miss, a wrong size, an inaccessible own upload, and another
        # account's hash are indistinguishable. Client SHA is only a hint to
        # reuse already-validated bytes; never creates a new physical file.
        if (blob is None or blob.raw_size != data.raw_size
                or not await self.blobs.lock_accessible_source(blob.id, user_id)):
            await self.db.rollback()
            return None
        locked = await self.blobs.find(user_id, fingerprint.raw_sha256, fingerprint.profile, lock=True)
        if locked is None or locked.id != blob.id:
            await self.db.rollback()
            return None
        # A hit uses the same upload budget as new multipart uploads; misses
        # are bounded by a separate preflight budget.
        await rate_limit(get_redis(), f"media:upload-attempts:{user_id}", 120)
        return await self._reuse_locked(user_id, locked, fingerprint, original_name)

    @staticmethod
    def _logical_url(ext: str) -> str:
        return f"/media/{datetime.now():%Y/%m/%d}/{uuid.uuid4().hex}{ext}"

    async def _lock_owner(self, user_id: int) -> None:
        await lock_media_storage(self.db)
        if not await self.blobs.lock_active_owner(user_id):
            raise HTTPException(401, "User not found")

    async def _lock_blob(self, user_id: int, fingerprint: Fingerprint) -> MediaBlob | None:
        await self._lock_owner(user_id)
        return await self.blobs.find(user_id, fingerprint.raw_sha256, fingerprint.profile, lock=True)

    def _verify_blob_file(self, blob: MediaBlob) -> None:
        root = self.media_dir.resolve()
        if not blob.path.startswith("/media/blobs/"):
            raise HTTPException(503, "Stored attachment unavailable")
        target = root / blob.path.removeprefix("/media/")
        try:
            resolved = target.resolve(strict=True)
            info = resolved.stat()
            if (resolved != target or not resolved.is_relative_to(root)
                    or not stat.S_ISREG(info.st_mode) or info.st_size != blob.size):
                raise ValueError("Invalid blob path or size")
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(503, "Stored attachment unavailable") from None

    async def _new_logical(self, user_id: int, blob: MediaBlob, original_name: str) -> dict:
        relative_path = self._logical_url(Path(blob.path).suffix)
        media = await self.repo.create(
            uploader_id=user_id, path=relative_path, original_name=original_name,
            size=blob.size, blob_id=blob.id,
        )
        return {"id": media.id, "url": relative_path,
                "original_name": media.original_name, "size": media.size}

    async def _reuse_locked(self, user_id: int, blob: MediaBlob, fingerprint: Fingerprint, original_name: str) -> dict:
        if blob.raw_size != fingerprint.raw_size:
            raise HTTPException(503, "Stored attachment unavailable")
        await asyncio.to_thread(self._verify_blob_file, blob)
        # A new logical reference is charged to the uploader even if no bytes
        # are allocated. Do not reject reuse just because physical disk is full.
        await enforce_media_quota(self.repo, blob.size, user_id, physical_size=0)
        result = await self._new_logical(user_id, blob, original_name)
        await self.db.commit()
        return result

    async def _reuse(self, user_id: int, fingerprint: Fingerprint, original_name: str) -> dict | None:
        blob = await self._lock_blob(user_id, fingerprint)
        if blob is None:
            return None
        return await self._reuse_locked(user_id, blob, fingerprint, original_name)

    async def _store(
        self, user_id: int, fingerprint: Fingerprint,
        processed_content: bytes, ext: str, original_name: str,
    ) -> dict:
        # Hash before the storage lock, then serialize first writers and
        # recheck: two first uploads may transform, but store only one blob.
        output_sha256 = await asyncio.to_thread(digest, processed_content)
        blob = await self._lock_blob(user_id, fingerprint)
        if blob is not None:
            return await self._reuse_locked(user_id, blob, fingerprint, original_name)

        path = f"/media/blobs/{datetime.now():%Y/%m/%d}/{uuid.uuid4().hex}{ext}"
        file_path = self.media_dir / path.removeprefix("/media/")
        await asyncio.to_thread(file_path.parent.mkdir, parents=True, exist_ok=True)
        await check_disk_space(file_path.parent, len(processed_content))
        await enforce_media_quota(self.repo, len(processed_content), user_id)
        blob = await self.blobs.create(
            owner_id=user_id, raw_sha256=fingerprint.raw_sha256, profile=fingerprint.profile,
            raw_size=fingerprint.raw_size, output_sha256=output_sha256, size=len(processed_content), path=path,
        )
        result = await self._new_logical(user_id, blob, original_name)
        await commit_upload(self.db, file_path, processed_content)
        return result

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
