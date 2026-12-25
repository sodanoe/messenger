"""Retrieve only ciphertext in chats the caller currently belongs to."""

from datetime import datetime

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chat, ChatMember, ChatMessage, MediaFile, User
from app.core.media_types import FILE_EXTENSION


class SearchRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def candidates(
        self, user_id: int, chat_id: int | None, cursor: int | None, limit: int, *,
        sender: str | None = None, since: datetime | None = None, until: datetime | None = None,
        attachment: str | None = None,
    ):
        query = (
            select(
                ChatMessage.id, ChatMessage.chat_id, Chat.name.label("chat_name"),
                ChatMessage.sender_id, User.username.label("sender_username"),
                ChatMessage.content_encrypted, ChatMessage.created_at, ChatMessage.thread_root_id,
                MediaFile.path.label("media_path"), MediaFile.original_name.label("media_name"),
            )
            .join(Chat, Chat.id == ChatMessage.chat_id)
            .join(ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id))
            .join(User, User.id == ChatMessage.sender_id)
            .outerjoin(MediaFile, MediaFile.id == ChatMessage.media_id)
            .where(ChatMessage.is_deleted.is_(False))
        )
        if chat_id is not None:
            query = query.where(ChatMessage.chat_id == chat_id)
        if sender is not None:
            query = query.where(func.lower(User.username).contains(sender.lower(), autoescape=True))
        if since is not None:
            query = query.where(ChatMessage.created_at >= since)
        if until is not None:
            query = query.where(ChatMessage.created_at < until)
        if attachment == "any":
            query = query.where(MediaFile.id.is_not(None))
        elif attachment == "file":
            query = query.where(MediaFile.path.endswith(FILE_EXTENSION))
        elif attachment == "image":
            query = query.where(MediaFile.id.is_not(None), ~MediaFile.path.endswith(FILE_EXTENSION))
        elif attachment == "none":
            query = query.where(MediaFile.id.is_(None))
        if cursor is not None:
            query = query.where(ChatMessage.id < cursor)
        return (await self.db.execute(query.order_by(ChatMessage.id.desc()).limit(limit))).all()

    async def still_visible(self, user_id: int, ids: list[int]) -> set[int]:
        if not ids:
            return set()
        rows = await self.db.scalars(
            select(ChatMessage.id)
            .join(ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id))
            .where(ChatMessage.id.in_(ids), ChatMessage.is_deleted.is_(False))
        )
        return set(rows)
