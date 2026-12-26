"""Conservative basename references for bounded media maintenance batches."""
from sqlalchemy import func, select

from app.models import ChatAvatar, CustomEmoji, MediaBlob, MediaFile, UserAvatar


class MediaReferenceRepository:
    def __init__(self, db):
        self.db = db

    async def known_basenames(self, names: set[str]) -> set[str]:
        if not names:
            return set()
        found = set()
        # Protect historical avatars, every pending/logical attachment and
        # physical blob, including legacy records with different path roots.
        for model in (MediaFile, MediaBlob, UserAvatar, ChatAvatar, CustomEmoji):
            column = model.file_location if model is CustomEmoji else model.path
            basename = func.regexp_replace(column, r"^.*/", "")
            found.update(await self.db.scalars(select(basename).where(basename.in_(names)).distinct()))
        return found
