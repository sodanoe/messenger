"""Blob lifetime coordination; caller owns the surrounding transaction."""
from app.repositories.message_attachment_repo import media_reference
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media_blob import MediaBlob
from app.models.media_file import MediaFile
from app.models.chat import ChatMember, ChatMessage
from app.models.user import User


class MediaBlobRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def find(self, owner_id: int, raw_sha256: str, profile: str, lock: bool = False) -> MediaBlob | None:
        query = select(MediaBlob).where(
            MediaBlob.owner_id == owner_id, MediaBlob.raw_sha256 == raw_sha256, MediaBlob.profile == profile,
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.db.scalar(query)

    async def lock_active_owner(self, owner_id: int) -> bool:
        # Acquire before blob rows, so account deletion and its CASCADE cannot
        # race new references or invert the user -> blob lock ordering.
        return await self.db.scalar(
            select(User.id).where(User.id == owner_id, User.is_active.is_(True), User.is_bot.is_(False))
            .with_for_update(read=True)
        ) is not None

    async def lock_accessible_source(self, blob_id: int, owner_id: int) -> bool:
        # Match the ordinary media ACL, but restrict use to uploads originally
        # belonging to this account. Lock the logical source before the blob
        # row, in the same order as cleanup, then recheck in a fresh statement.
        visible = (
            select(ChatMessage.id).join(ChatMember, ChatMember.chat_id == ChatMessage.chat_id)
            .where(media_reference(), ChatMessage.is_deleted.is_(False),
                   ChatMember.user_id == owner_id).exists()
        )
        unattached = ~select(ChatMessage.id).where(media_reference()).exists()
        predicate = (MediaFile.blob_id == blob_id, MediaFile.uploader_id == owner_id, visible | unattached)
        source = await self.db.scalar(
            select(MediaFile.id).where(*predicate).order_by(MediaFile.id).limit(1).with_for_update(read=True)
        )
        if source is None:
            return False
        return await self.db.scalar(select(MediaFile.id).where(MediaFile.id == source, *predicate)) is not None

    async def create(self, **fields) -> MediaBlob:
        blob = MediaBlob(**fields)
        self.db.add(blob)
        await self.db.flush()
        return blob

    async def owner_ids(self, owner_id: int) -> list[int]:
        return list(await self.db.scalars(select(MediaBlob.id).where(MediaBlob.owner_id == owner_id)))

    async def collect_unused(self, blob_ids: list[int]) -> list[str]:
        if not blob_ids:
            return []
        # Every reference writer holds the blob row lock through commit.
        # Concurrent deletion paths acquire overlapping blob locks in ID order.
        locked = list(await self.db.scalars(
            select(MediaBlob.id).where(MediaBlob.id.in_(set(blob_ids)))
            .order_by(MediaBlob.id).with_for_update()
        ))
        if not locked:
            return []
        # A fresh statement after locks sees any concurrently committed
        # reference, including unattached uploads. RESTRICT is the final guard.
        return list(await self.db.scalars(
            delete(MediaBlob).where(
                MediaBlob.id.in_(locked),
                ~select(MediaFile.id).where(MediaFile.blob_id == MediaBlob.id).exists(),
            ).returning(MediaBlob.path)
        ))
