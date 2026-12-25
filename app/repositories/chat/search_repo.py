"""Retrieve only ciphertext in chats the caller currently belongs to."""

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chat, ChatMember, ChatMessage, User


class SearchRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def candidates(self, user_id: int, chat_id: int | None, cursor: int | None, limit: int):
        query = (
            select(
                ChatMessage.id, ChatMessage.chat_id, Chat.name.label("chat_name"),
                ChatMessage.sender_id, User.username.label("sender_username"),
                ChatMessage.content_encrypted, ChatMessage.created_at, ChatMessage.thread_root_id,
            )
            .join(Chat, Chat.id == ChatMessage.chat_id)
            .join(ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id))
            .join(User, User.id == ChatMessage.sender_id)
            .where(ChatMessage.is_deleted.is_(False))
        )
        if chat_id is not None:
            query = query.where(ChatMessage.chat_id == chat_id)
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
