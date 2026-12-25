from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatMessageReaction, CustomEmoji


class ReactionRepo:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(
        self,
        message_id: int,
        user_id: int,
        emoji: str,
        custom_emoji_id: int | None = None,
    ) -> ChatMessageReaction:
        chat_message_reaction = ChatMessageReaction(
            message_id=message_id,
            user_id=user_id,
            emoji=emoji,
            custom_emoji_id=custom_emoji_id,
        )
        self.db.add(chat_message_reaction)
        await self.db.flush()
        await self.db.refresh(chat_message_reaction)
        return chat_message_reaction

    async def for_user(self, message_id: int, user_id: int) -> set[str]:
        rows = await self.db.scalars(select(ChatMessageReaction.emoji).where(
            ChatMessageReaction.message_id == message_id, ChatMessageReaction.user_id == user_id
        ))
        return set(rows)

    async def remove(self, message_id: int, user_id: int, emoji: str) -> bool:
        deleted = await self.db.scalar(
            delete(ChatMessageReaction).where(
                ChatMessageReaction.message_id == message_id,
                ChatMessageReaction.user_id == user_id,
                ChatMessageReaction.emoji == emoji,
            ).returning(ChatMessageReaction.id)
        )
        return deleted is not None

    async def with_sticker_paths(self, message_ids: list[int]):
        if not message_ids:
            return []
        rows = await self.db.execute(
            select(ChatMessageReaction, CustomEmoji.file_location)
            .outerjoin(CustomEmoji, CustomEmoji.id == ChatMessageReaction.custom_emoji_id)
            .where(ChatMessageReaction.message_id.in_(message_ids))
            .order_by(ChatMessageReaction.id)
        )
        return rows.all()
