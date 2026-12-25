"""Bookmarks are personal membership-scoped preferences, not message edits."""
import asyncio

from fastapi import HTTPException
from sqlalchemy import and_, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto.service import async_decrypt_safe
from app.models.chat import Chat, ChatMember, ChatMessage
from app.models.saved_message import SavedMessage
from app.models.user import User
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.message_repo import MessageRepo
from app.ws.pubsub import publish


class SavedMessageService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.chats = ChatRepo(db)
        self.messages = MessageRepo(db)

    async def require_visible(self, chat_id: int, message_id: int, user_id: int):
        if not await self.messages.locate_visible(chat_id, message_id, user_id):
            raise HTTPException(404, "Message not found")

    async def get_state(self, chat_id: int, message_id: int, user_id: int) -> dict:
        await self.require_visible(chat_id, message_id, user_id)
        existing = await self.db.scalar(select(SavedMessage.id).where(
            SavedMessage.chat_id == chat_id, SavedMessage.message_id == message_id, SavedMessage.user_id == user_id,
        ))
        return {"saved": existing is not None}

    async def set_state(self, chat_id: int, message_id: int, user_id: int, saved: bool) -> dict:
        # Same lock order as message deletion and membership changes.
        if not await self.chats.lock(chat_id):
            raise HTTPException(404, "Message not found")
        await self.require_visible(chat_id, message_id, user_id)
        if saved:
            statement = insert(SavedMessage).values(
                chat_id=chat_id, message_id=message_id, user_id=user_id,
            ).on_conflict_do_nothing(index_elements=[SavedMessage.user_id, SavedMessage.message_id])
        else:
            statement = delete(SavedMessage).where(
                SavedMessage.chat_id == chat_id, SavedMessage.message_id == message_id, SavedMessage.user_id == user_id,
            )
        changed = await self.db.scalar(statement.returning(SavedMessage.id))
        if changed is not None:
            await self.db.commit()
            await publish(user_id, {"type": "saved_messages_updated", "user_id": user_id})
        return {"saved": saved}

    @staticmethod
    def _visible(query, user_id: int):
        return (
            query.select_from(SavedMessage)
            .join(ChatMember, and_(ChatMember.chat_id == SavedMessage.chat_id, ChatMember.user_id == SavedMessage.user_id))
            .join(ChatMessage, and_(ChatMessage.id == SavedMessage.message_id, ChatMessage.chat_id == SavedMessage.chat_id))
            .where(SavedMessage.user_id == user_id, ChatMessage.is_deleted.is_(False))
        )

    async def list_saved(self, user_id: int, cursor: int | None, limit: int) -> dict:
        stmt = self._visible(select(
            SavedMessage.id, SavedMessage.chat_id, SavedMessage.message_id, SavedMessage.saved_at,
            ChatMessage.thread_root_id, ChatMessage.content_encrypted, ChatMessage.media_id,
            Chat.name.label("chat_name"), User.username.label("sender_username"),
        ), user_id).join(Chat, Chat.id == SavedMessage.chat_id).join(User, User.id == ChatMessage.sender_id)
        if cursor is not None:
            stmt = stmt.where(SavedMessage.id < cursor)
        rows = (await self.db.execute(stmt.order_by(SavedMessage.id.desc()).limit(limit + 1))).all()
        page = rows[:limit]
        contents = await asyncio.gather(*(async_decrypt_safe(row.content_encrypted) for row in page))
        # Membership, deletion or a removal on another device may have
        # changed while the page was being decrypted.
        visible_ids = set(await self.db.scalars(self._visible(select(SavedMessage.id), user_id).where(
            SavedMessage.id.in_([row.id for row in page]),
        ))) if page else set()
        return {
            "messages": [
                {"id": row.id, "chat_id": row.chat_id, "message_id": row.message_id, "thread_root_id": row.thread_root_id,
                 "chat_name": row.chat_name, "sender_username": row.sender_username, "content_preview": (content or "")[:240],
                 "has_media": row.media_id is not None, "saved_at": row.saved_at}
                for row, content in zip(page, contents) if row.id in visible_ids
            ],
            "next_cursor": page[-1].id if len(rows) > limit else None,
        }
