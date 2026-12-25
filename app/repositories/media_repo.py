from sqlalchemy import select, delete, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
from app.models.media_file import MediaFile
from app.models.chat import ChatMember, ChatMessage
from app.models.user import User
from app.models.avatar import ChatAvatar, UserAvatar
from app.core.media_types import FILE_EXTENSION


class MediaRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self, uploader_id: int, path: str, original_name: str, size: int
    ) -> MediaFile:
        media = MediaFile(
            uploader_id=uploader_id,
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
            ChatMessage.media_id == MediaFile.id, ChatMessage.is_deleted.is_(False)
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
                MediaFile.id.in_(select(ChatMessage.media_id).where(ChatMessage.chat_id == chat_id))
            ).order_by(MediaFile.id).with_for_update()
        )
        return list(rows)

    async def remove_unreferenced(self, locked_ids: list[int]) -> list[str]:
        if not locked_ids:
            return []
        rows = await self.db.scalars(
            delete(MediaFile).where(MediaFile.id.in_(locked_ids), ~self._live_reference())
            .returning(MediaFile.path)
        )
        return list(rows)

    async def prune_expired(self, cutoff: datetime, abandoned_cutoff: datetime) -> list[str]:
        # Old uploads with no messages and historical soft-deleted messages
        # can be reclaimed faster than the retention of live attachments.
        had_reference = select(ChatMessage.id).where(ChatMessage.media_id == MediaFile.id).exists()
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
        paths = await self.db.scalars(
            delete(MediaFile).where(MediaFile.id.in_(ids), eligible).returning(MediaFile.path)
        )
        return list(paths)

    async def gallery(self, chat_id: int, cursor: int | None, limit: int):
        query = select(ChatMessage.id, MediaFile.path).join(
            MediaFile, MediaFile.id == ChatMessage.media_id
        ).where(
            ChatMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False),
            ~MediaFile.path.endswith(FILE_EXTENSION),
        )
        if cursor is not None:
            query = query.where(ChatMessage.id < cursor)
        return (await self.db.execute(query.order_by(ChatMessage.id.desc()).limit(limit))).all()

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
        if user_id is not None:
            attachments = attachments.where(MediaFile.uploader_id == user_id)
            user_avatars = user_avatars.where(UserAvatar.user_id == user_id)
        total = attachments.scalar_subquery() + user_avatars.scalar_subquery()
        if user_id is None:
            total += select(func.coalesce(func.sum(ChatAvatar.size), 0)).scalar_subquery()
        return await self.db.scalar(select(total)) or 0
