"""Shared pins are bounded collaborative metadata, not copies of messages."""
import asyncio

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.crypto.service import async_decrypt_safe
from app.models.chat import Chat, ChatMember, ChatMessage, ChatType
from app.models.pinned_message import PinnedMessage
from app.models.user import User
from app.repositories.block_repo import BlockRepository
from app.repositories.chat.chat_repo import ChatRepo
from app.repositories.chat.member_repo import MemberRepo
from app.repositories.chat.message_repo import MessageRepo
from app.services.chat_policy import require_active_chat
from app.ws.pubsub import publish_to_many

MAX_PINS = 50


class PinnedMessageService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.chats = ChatRepo(db)
        self.members = MemberRepo(db)
        self.messages = MessageRepo(db)
        self.blocks = BlockRepository(db)

    async def require_member(self, chat_id: int, user_id: int, *, lock: bool = False) -> Chat:
        chat = await (self.chats.lock(chat_id) if lock else self.chats.get_by_id(chat_id))
        if not chat or not await self.members.get_single_member(chat_id, user_id):
            raise HTTPException(404, "Conversation not found")
        return chat

    async def blocked_direct(self, chat: Chat, user_id: int) -> bool:
        if chat.type != ChatType.direct:
            return False
        peers = [uid for uid in await self.members.get_member_ids(chat.id) if uid != user_id]
        for uid in peers:
            if await self.blocks.any_between(user_id, uid):
                return True
        return False

    async def can_modify(self, chat: Chat, user_id: int) -> bool:
        return not chat.archived and not await self.blocked_direct(chat, user_id)

    async def require_visible(self, chat_id: int, message_id: int, user_id: int) -> None:
        if not await self.messages.locate_visible(chat_id, message_id, user_id):
            raise HTTPException(404, "Message not found")

    async def get_state(self, chat_id: int, message_id: int, user_id: int) -> dict:
        chat = await self.require_member(chat_id, user_id)
        await self.require_visible(chat_id, message_id, user_id)
        pin = await self.db.scalar(select(PinnedMessage.id).where(
            PinnedMessage.chat_id == chat_id, PinnedMessage.message_id == message_id,
        ))
        return {"pinned": pin is not None, "can_modify": await self.can_modify(chat, user_id)}

    async def set_state(self, chat_id: int, message_id: int, user_id: int, pinned: bool) -> dict:
        chat = await self.require_member(chat_id, user_id, lock=True)
        await self.require_visible(chat_id, message_id, user_id)
        require_active_chat(chat)
        if await self.blocked_direct(chat, user_id):
            raise HTTPException(403, "Contact unavailable")
        row = await self.db.scalar(select(PinnedMessage).where(
            PinnedMessage.chat_id == chat_id, PinnedMessage.message_id == message_id,
        ))
        # Count under the conversation lock, with idempotent repeats at capacity.
        if pinned and row is None:
            total = await self.db.scalar(select(func.count(PinnedMessage.id)).where(PinnedMessage.chat_id == chat_id))
            if total >= MAX_PINS:
                raise HTTPException(409, "Too many pinned messages")
            self.db.add(PinnedMessage(chat_id=chat_id, message_id=message_id, pinned_by_id=user_id))
        elif not pinned and row is not None:
            await self.db.execute(delete(PinnedMessage).where(PinnedMessage.id == row.id))
        else:
            return {"pinned": pinned, "can_modify": True}
        await self.db.commit()
        await publish_to_many(await self.members.get_member_ids(chat_id), {"type":"pins_updated","chat_id":chat_id})
        return {"pinned": pinned, "can_modify": True}

    @staticmethod
    def _visible(query, chat_id: int, user_id: int):
        return (
            query.select_from(PinnedMessage)
            .join(ChatMember, and_(ChatMember.chat_id == PinnedMessage.chat_id, ChatMember.user_id == user_id))
            .join(ChatMessage, and_(ChatMessage.id == PinnedMessage.message_id, ChatMessage.chat_id == PinnedMessage.chat_id))
            .where(PinnedMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False))
        )

    async def list_pins(self, chat_id: int, user_id: int, cursor: int | None, limit: int) -> dict:
        chat = await self.require_member(chat_id, user_id)
        actor = aliased(User, name="pin_actor")
        stmt = self._visible(select(
            PinnedMessage.id, PinnedMessage.chat_id, PinnedMessage.message_id, PinnedMessage.pinned_at,
            ChatMessage.thread_root_id, ChatMessage.content_encrypted, ChatMessage.media_id,
            User.username.label("sender_username"), actor.username.label("pinned_by_username"),
        ), chat_id, user_id).join(User, User.id == ChatMessage.sender_id).outerjoin(actor, actor.id == PinnedMessage.pinned_by_id)
        if cursor is not None:
            stmt = stmt.where(PinnedMessage.id < cursor)
        rows = (await self.db.execute(stmt.order_by(PinnedMessage.id.desc()).limit(limit + 1))).all()
        page = rows[:limit]
        contents = await asyncio.gather(*(async_decrypt_safe(row.content_encrypted) for row in page))
        visible_ids = set(await self.db.scalars(self._visible(select(PinnedMessage.id), chat_id, user_id).where(
            PinnedMessage.id.in_([row.id for row in page]),
        ))) if page else set()
        # A previously authorized user may have left while decrypting.
        await self.require_member(chat_id, user_id)
        return {
            "messages": [
                {"id":row.id,"chat_id":row.chat_id,"message_id":row.message_id,"thread_root_id":row.thread_root_id,
                 "sender_username":row.sender_username,"pinned_by_username":row.pinned_by_username,
                 "content_preview":(content or "")[:240],"has_media":row.media_id is not None,"pinned_at":row.pinned_at}
                for row, content in zip(page, contents) if row.id in visible_ids
            ],
            "next_cursor": page[-1].id if len(rows) > limit else None,
            "can_modify": await self.can_modify(chat, user_id),
        }
