from app.repositories.message_attachment_repo import media_reference
from sqlalchemy import select, delete, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
from app.models.media_file import MediaFile
from app.models.message_attachment import MessageAttachment
from app.models.media_blob import MediaBlob
from app.models.video_poster import VideoPoster
from app.repositories.media_blob_repo import MediaBlobRepository
from app.models.chat import ChatMember, ChatMessage
from app.models.user import User
from app.models.avatar import ChatAvatar, UserAvatar
from app.core.media_types import FILE_EXTENSION


class MediaRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.blobs = MediaBlobRepository(db)

    async def create(
        self, uploader_id: int, path: str, original_name: str, size: int, blob_id: int | None = None
    ) -> MediaFile:
        media = MediaFile(
            uploader_id=uploader_id,
            blob_id=blob_id,
            path=path,
            original_name=original_name,
            size=size,
        )
        self.db.add(media)
        await self.db.flush()
        await self.db.refresh(media)
        return media

    async def get_by_id(self, media_id: int) -> MediaFile | None:
        result = await self.db.execute(
            select(MediaFile).where(MediaFile.id == media_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _live_reference():
        return select(ChatMessage.id).where(
            media_reference(), ChatMessage.is_deleted.is_(False)
        ).exists()

    async def lock_files(self, ids: list[int]) -> list[int]:
        # Match the send path (which takes a shared row lock), lock in ID order.
        if not ids:
            return []
        rows = await self.db.scalars(
            select(MediaFile.id).where(MediaFile.id.in_(ids))
            .order_by(MediaFile.id).with_for_update()
        )
        return list(rows)

    async def lock_chat_files(self, chat_id: int) -> list[int]:
        rows = await self.db.scalars(
            select(MediaFile.id).where(
                select(ChatMessage.id).where(ChatMessage.chat_id == chat_id, media_reference()).correlate(MediaFile).exists()
            ).order_by(MediaFile.id).with_for_update()
        )
        return list(rows)

    async def remove_unreferenced(self, locked_ids: list[int]) -> list[str]:
        if not locked_ids:
            return []
        rows = await self.db.execute(
            delete(MediaFile).where(MediaFile.id.in_(locked_ids), ~self._live_reference())
            .returning(MediaFile.path, MediaFile.blob_id)
        )
        return await self._physical_paths(rows.all())

    async def prune_expired(self, cutoff: datetime, abandoned_cutoff: datetime) -> list[str]:
        # Old uploads with no messages and historical soft-deleted messages
        # can be reclaimed faster than the retention of live attachments.
        had_reference = select(ChatMessage.id).where(media_reference()).exists()
        eligible = or_(
            MediaFile.created_at < cutoff,
            and_(~self._live_reference(), or_(had_reference, MediaFile.created_at < abandoned_cutoff)),
        )
        ids = list(await self.db.scalars(
            select(MediaFile.id).where(eligible).order_by(MediaFile.id)
            .limit(1000).with_for_update(skip_locked=True)
        ))
        if not ids:
            return []
        # Re-evaluate in a new statement after locks. A send concurrent with
        # the initial snapshot may have committed a live reference.
        rows = await self.db.execute(
            delete(MediaFile).where(MediaFile.id.in_(ids), eligible).returning(MediaFile.path, MediaFile.blob_id)
        )
        return await self._physical_paths(rows.all())

    async def _physical_paths(self, rows) -> list[str]:
        legacy = [path for path, blob_id in rows if blob_id is None]
        blobs = [blob_id for _, blob_id in rows if blob_id is not None]
        return legacy + await self.blobs.collect_unused(blobs)

    async def gallery(self, chat_id: int, user_id: int, cursor: int | None, limit: int):
        # Page whole messages, not attachment rows, so a cursor cannot cut
        # through an album and silently drop its remaining photos.
        query = select(ChatMessage.id).join(
            ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id)
        ).where(
            ChatMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False),
            select(MediaFile.id).where(media_reference(), ~MediaFile.path.endswith(FILE_EXTENSION)).correlate(ChatMessage).exists(),
        )
        if cursor is not None:
            query = query.where(ChatMessage.id < cursor)
        page = query.order_by(ChatMessage.id.desc()).limit(limit).cte("gallery_page")
        refs = select(ChatMessage.id.label("id"), MediaFile.path, MediaFile.id.label("attachment_id"),
                      func.coalesce(MessageAttachment.position, 0).label("position")).select_from(ChatMessage).join(
            page, page.c.id == ChatMessage.id
        ).join(
            MediaFile, media_reference()
        ).outerjoin(MessageAttachment, and_(MessageAttachment.message_id == ChatMessage.id,
                                            MessageAttachment.media_id == MediaFile.id)).where(
            ~MediaFile.path.endswith(FILE_EXTENSION)
        )
        return (await self.db.execute(refs.order_by(ChatMessage.id.desc(), "position"))).all()

    async def list_files(self, chat_id: int, user_id: int, cursor: int | None, limit: int, q: str):
        query = (
            select(ChatMessage.id.label("message_id"), ChatMessage.thread_root_id, ChatMessage.created_at,
                   User.username.label("sender_username"), MediaFile.path, MediaFile.original_name, MediaFile.size)
            .join(MediaFile, MediaFile.id == ChatMessage.media_id)
            .join(ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id))
            .join(User, User.id == ChatMessage.sender_id)
            .where(ChatMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False),
                   MediaFile.path.endswith(FILE_EXTENSION))
        )
        if q:
            query = query.where(func.lower(MediaFile.original_name).contains(q.lower(), autoescape=True))
        if cursor is not None:
            query = query.where(ChatMessage.id < cursor)
        return (await self.db.execute(query.order_by(ChatMessage.id.desc()).limit(limit))).all()

    async def get_total_size(self, user_id: int | None = None) -> int:
        attachments = select(func.coalesce(func.sum(MediaFile.size), 0))
        user_avatars = select(func.coalesce(func.sum(UserAvatar.size), 0))
        if user_id is None:
            attachments = attachments.where(MediaFile.blob_id.is_(None))
        if user_id is not None:
            attachments = attachments.where(MediaFile.uploader_id == user_id)
            user_avatars = user_avatars.where(UserAvatar.user_id == user_id)
        # Posters are stored once per physical blob, including for logical
        # aliases. Charge their exact bytes to the physical and owner budgets.
        posters = select(func.coalesce(func.sum(func.octet_length(VideoPoster.image)), 0))
        if user_id is not None:
            posters = posters.join(MediaBlob, VideoPoster.blob_id == MediaBlob.id).where(MediaBlob.owner_id == user_id)
        total = attachments.scalar_subquery() + user_avatars.scalar_subquery() + posters.scalar_subquery()
        if user_id is None:
            total += select(func.coalesce(func.sum(ChatAvatar.size), 0)).scalar_subquery()
            total += select(func.coalesce(func.sum(MediaBlob.size), 0)).scalar_subquery()
        return await self.db.scalar(select(total)) or 0
