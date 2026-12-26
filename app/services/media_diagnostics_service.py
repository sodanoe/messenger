"""Read-only administrative media diagnostics; no content or paths disclosed."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.models import ChatAvatar, ChatMessage, CustomEmoji, MediaBlob, MediaFile, UserAvatar
from app.services.media_orphan_scan import discover, summarize


SCAN_EXECUTOR = ThreadPoolExecutor(max_workers=1)


class MediaDiagnosticsService:
    def __init__(self, db):
        self.db = db

    async def _reference_names(self, names: set[str]) -> set[str]:
        if not names:
            return set()
        found = set()
        # Protect even legacy records with different absolute prefixes, as
        # the CLI does. Query only the bounded candidate basename set; no
        # private path is returned to the caller.
        for model in (MediaFile, MediaBlob, UserAvatar, ChatAvatar, CustomEmoji):
            column = model.file_location if model is CustomEmoji else model.path
            basename = func.regexp_replace(column, r"^.*/", "")
            found.update(await self.db.scalars(select(basename).where(basename.in_(names)).distinct()))
        return found

    async def _retention(self, now: datetime) -> dict:
        live = select(ChatMessage.id).where(
            ChatMessage.media_id == MediaFile.id, ChatMessage.is_deleted.is_(False)
        ).exists()
        had_reference = select(ChatMessage.id).where(ChatMessage.media_id == MediaFile.id).exists()
        cutoff = now - timedelta(days=settings.MEDIA_TTL_DAYS)
        abandoned_cutoff = now - timedelta(hours=settings.MEDIA_UNATTACHED_TTL_HOURS)
        expired_live = and_(MediaFile.created_at < cutoff, live)
        inactive_eligible = and_(~live, or_(
            MediaFile.created_at < cutoff, had_reference, MediaFile.created_at < abandoned_cutoff,
        ))
        row = (await self.db.execute(select(
            func.count(MediaFile.id).filter(expired_live),
            func.coalesce(func.sum(MediaFile.size).filter(expired_live),0),
            func.count(MediaFile.id).filter(inactive_eligible),
            func.coalesce(func.sum(MediaFile.size).filter(inactive_eligible),0),
        ))).one()
        return dict(zip(
            ("expired_live_count","expired_live_logical_bytes","inactive_eligible_count","inactive_eligible_logical_bytes"),
            map(int, row), strict=True,
        ))

    async def report(self) -> dict:
        now = datetime.now(timezone.utc)
        try:
            loop = asyncio.get_running_loop()
            scan = await asyncio.wait_for(
                loop.run_in_executor(SCAN_EXECUTOR, discover, Path(settings.MEDIA_DIR)), timeout=3.0
            )
            # No global upload lock for a read-only snapshot. A later
            # destructive operation must independently recheck all references.
            async with asyncio.timeout(5):
                await self.db.execute(text("SET LOCAL statement_timeout = '2500ms'"))
                known = await self._reference_names({item.relative.name for item in scan.candidates})
                retention = await self._retention(now)
        except (OSError, RuntimeError, ValueError, TimeoutError, SQLAlchemyError):
            raise HTTPException(503, "Media diagnostic report unavailable") from None
        finally:
            await self.db.rollback()
        return {"sampled_at":now.isoformat(), **summarize(scan, known), **retention}
