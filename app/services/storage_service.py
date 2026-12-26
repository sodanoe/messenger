"""Aggregate administrative storage metrics; no member paths or filesystem scan."""
import asyncio
from datetime import datetime, timezone
import shutil

from fastapi import HTTPException
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import func, select

from app.core.config import settings
from app.models.avatar import ChatAvatar, UserAvatar
from app.models.media_file import MediaFile
from app.models.media_blob import MediaBlob
from app.schemas.storage import StorageSample
from app.services.media_policy import max_upload_mb

CACHE_KEY = "admin:storage:overview:v2"
CACHE_TTL = 30


class StorageService:
    def __init__(self, db, redis):
        self.db = db
        self.redis = redis

    async def sample(self) -> dict:
        media = select(
            func.coalesce(func.sum(MediaFile.size), 0).label("attachment_bytes"),
            func.count(MediaFile.id).label("attachment_count"),
        ).subquery()
        physical_attachments = (
            select(func.coalesce(func.sum(MediaFile.size), 0)).where(MediaFile.blob_id.is_(None)).scalar_subquery()
            + select(func.coalesce(func.sum(MediaBlob.size), 0)).scalar_subquery()
        )
        avatar_sizes = [
            select(func.coalesce(func.sum(model.size), 0)).scalar_subquery()
            for model in (UserAvatar, ChatAvatar)
        ]
        database_bytes, logical_bytes, attachment_bytes, attachments, avatar_bytes = (
            await self.db.execute(
                select(func.pg_database_size(func.current_database()),
                       media.c.attachment_bytes, physical_attachments, media.c.attachment_count,
                       avatar_sizes[0] + avatar_sizes[1]).select_from(media)
            )
        ).one()
        try:
            disk = await asyncio.to_thread(shutil.disk_usage, settings.MEDIA_DIR)
        except OSError:
            disk = None
        return {
            "sampled_at": datetime.now(timezone.utc).isoformat(),
            "database_bytes": int(database_bytes),
            "attachment_bytes": int(attachment_bytes),
            "logical_attachment_bytes": int(logical_bytes),
            "deduplicated_bytes": max(0, int(logical_bytes - attachment_bytes)),
            "attachment_count": int(attachments),
            "avatar_bytes": int(avatar_bytes),
            "disk_total_bytes": disk.total if disk else None,
            "disk_used_bytes": disk.used if disk else None,
            "disk_free_bytes": disk.free if disk else None,
        }

    async def overview(self) -> dict:
        # Share a cached sample across workers, without caching policy controls.
        try:
            raw = await self.redis.get(CACHE_KEY)
            try:
                sample = StorageSample.model_validate_json(raw) if raw else None
            except ValidationError:
                sample = None
            now = datetime.now(timezone.utc)
            if sample is not None and (sample.sampled_at.tzinfo is None or not 0 <= (now - sample.sampled_at).total_seconds() <= CACHE_TTL):
                sample = None
            if sample is None:
                sample = StorageSample.model_validate(await self.sample())
                await self.redis.set(CACHE_KEY, sample.model_dump_json(), ex=CACHE_TTL)
        except RedisError:
            raise HTTPException(503, "Storage overview unavailable") from None
        return {
            **sample.model_dump(),
            "max_upload_mb": await max_upload_mb(self.redis),
            "hard_max_upload_mb": settings.MEDIA_MAX_UPLOAD_MB,
            "storage_limit_mb": settings.MEDIA_STORAGE_LIMIT_MB,
            "user_limit_mb": settings.MEDIA_USER_LIMIT_MB,
            "min_free_mb": settings.MEDIA_MIN_FREE_MB,
            "ttl_days": settings.MEDIA_TTL_DAYS,
            "unattached_ttl_hours": settings.MEDIA_UNATTACHED_TTL_HOURS,
        }
