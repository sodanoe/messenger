from sqlalchemy import case, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.channel import Channel
from app.models.chat import Chat, ChatMember, ChatMessage, ChatType
from app.models.media_file import MediaFile
from app.services.attachment import FILE_EXTENSION


class ChatRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self, type: ChatType, name: str | None, created_by_id: int | None
    ) -> Chat:
        chat = Chat(type=type, name=name, created_by_id=created_by_id)
        self.db.add(chat)
        await self.db.flush()
        await self.db.refresh(chat)
        return chat

    async def get_by_id(self, chat_id: int) -> Chat | None:
        result = await self.db.execute(select(Chat).where(Chat.id == chat_id))
        return result.scalar_one_or_none()

    async def lock(self, chat_id: int) -> Chat | None:
        """Serialize writes in a single conversation until commit."""
        return await self.db.scalar(
            select(Chat).where(Chat.id == chat_id).with_for_update()
        )

    async def get_user_chats_with_details(self, user_id: int):
        latest = (
            select(ChatMessage.id)
            .where(ChatMessage.chat_id == Chat.id)
            .where(ChatMessage.is_deleted.is_(False))
            .order_by(desc(ChatMessage.id))
            .limit(1)
            .correlate(Chat)
        )
        # Usually the visible message is itself the latest incoming one.
        # Only look further back if the current user sent the last message.
        incoming = case(
            (
                ChatMessage.sender_id == user_id,
                latest.where(ChatMessage.sender_id != user_id).scalar_subquery(),
            ),
            else_=ChatMessage.id,
        )
        stmt = (
            select(
                Chat,
                Channel,
                incoming.label("last_incoming_id"),
                ChatMember.last_read_message_id.label("read_through"),
                ChatMessage.id.label("last_message_id"),
                ChatMessage.sender_id.label("last_sender_id"),
                ChatMessage.content_encrypted.label("last_msg_content"),
                ChatMessage.created_at.label("last_msg_at"),
                ChatMessage.media_id.label("last_msg_media_id"),
                case((MediaFile.path.endswith(FILE_EXTENSION), MediaFile.original_name), else_=None).label("last_msg_file_name"),
            )
            .join(ChatMember, ChatMember.chat_id == Chat.id)
            .outerjoin(Channel, Channel.chat_id == Chat.id)
            .outerjoin(ChatMessage, ChatMessage.id == latest.scalar_subquery())
            .outerjoin(MediaFile, MediaFile.id == ChatMessage.media_id)
            .where(ChatMember.user_id == user_id)
            .order_by(desc(func.coalesce(ChatMessage.created_at, Chat.created_at)))
        )

        result = await self.db.execute(stmt)
        return result.all()

    async def get_user_chats(self, user_id: int) -> list[Chat]:
        result = await self.db.execute(
            select(Chat)
            .join(ChatMember, ChatMember.chat_id == Chat.id)
            .where(ChatMember.user_id == user_id)
        )
        return list(result.scalars().all())
