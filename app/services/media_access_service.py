"""Private-media authorization and resolved file metadata.

The database connection is returned before the router starts streaming bytes.
"""
import asyncio
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.media_types import FILE_EXTENSION, IMAGE_EXTENSIONS
from app.repositories.media_access_repo import MediaAccessRepository
from app.services.attachment import attachment_name


@dataclass(frozen=True)
class AuthorizedFile:
    target: Path
    file_stat: os.stat_result
    filename: str | None
    acl_ms: float
    fs_ms: float


class MediaAccessService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = MediaAccessRepository(db)

    async def authorize(self, path: str, user_id: int) -> AuthorizedFile:
        fs_started = perf_counter()

        def resolve_target():
            root = Path(settings.MEDIA_DIR).resolve()
            return root, (root / path).resolve()

        try:
            root, target = await asyncio.to_thread(resolve_target)
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(404) from None
        fs_ms = (perf_counter() - fs_started) * 1000
        generic = target.suffix.lower() == FILE_EXTENSION
        if (
            not target.is_relative_to(root)
            or target.suffix.lower() != Path(path).suffix.lower()
            or (not generic and target.suffix.lower() not in IMAGE_EXTENSIONS)
            or (generic and path.startswith("avatars/"))
        ):
            raise HTTPException(404)

        acl_started = perf_counter()
        try:
            allowed = await self.repo.lookup(path, user_id, generic)
        finally:
            await self.db.rollback()
        acl_ms = (perf_counter() - acl_started) * 1000
        if not allowed:
            raise HTTPException(404)

        fs_started = perf_counter()
        try:
            file_stat = await asyncio.to_thread(target.stat)
        except OSError:
            raise HTTPException(404) from None
        if not stat.S_ISREG(file_stat.st_mode):
            raise HTTPException(404)
        fs_ms += (perf_counter() - fs_started) * 1000
        return AuthorizedFile(target, file_stat, attachment_name(allowed) if generic else None, acl_ms, fs_ms)
