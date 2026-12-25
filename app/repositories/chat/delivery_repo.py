"""PostgreSQL change positions are assigned while holding the conversation lock."""

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chat, ChatMember, ChatMessage, ChatMessageReaction
from app.models.delivery import MessageDelivery as Delivery


class DeliveryRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def lookup(self, chat_id: int, sender_id: int, client_id: UUID):
        return await self.db.scalar(
            select(Delivery).where(
                Delivery.chat_id == chat_id,
                Delivery.sender_id == sender_id,
                Delivery.client_id == client_id,
            )
        )

    async def record(
        self,
        chat_id: int,
        message_id: int,
        sender_id: int | None = None,
        client_id: UUID | None = None,
    ) -> int:
        # Keep the original request key through edits, reactions and soft deletion.
        stmt = insert(Delivery).values(
            chat_id=chat_id,
            message_id=message_id,
            sender_id=sender_id if client_id else None,
            client_id=client_id,
        )
        return await self.db.scalar(
            stmt.on_conflict_do_update(
                index_elements=[Delivery.message_id],
                set_={"version": stmt.excluded.version},
            ).returning(Delivery.version)
        )

    async def latest(self, chat_id: int) -> int:
        return (
            await self.db.scalar(
                select(func.max(Delivery.version)).where(Delivery.chat_id == chat_id)
            )
            or 0
        )

    async def page(self, chat_id: int, after: int, through: int, limit: int):
        return (
            await self.db.execute(
                select(Delivery.version, Delivery.message_id)
                .where(
                    Delivery.chat_id == chat_id,
                    Delivery.version > after,
                    Delivery.version <= through,
                )
                .order_by(Delivery.version)
                .limit(limit)
            )
        ).all()

    @staticmethod
    def account_affected(user_id: int):
        # Cascades also remove the user's reactions on other people's messages.
        affected = select(ChatMessage.chat_id, ChatMessage.id).where(
            (ChatMessage.sender_id == user_id)
            | ChatMessage.id.in_(
                select(ChatMessageReaction.message_id).where(
                    ChatMessageReaction.user_id == user_id
                )
            )
        )
        # A removed thread reply changes its surviving root's reply count.
        affected = affected.union(select(ChatMessage.chat_id, ChatMessage.thread_root_id).where(
            ChatMessage.sender_id == user_id, ChatMessage.thread_root_id.is_not(None),
        ))
        return affected

    async def account_chat_ids(self, user_id: int, *, lock: bool = False) -> set[int]:
        # Lock memberships and delivery history together in ascending order,
        # not in separate passes that could deadlock account removals.
        affected = self.account_affected(user_id)
        statement = select(Chat.id).where(
            Chat.id.in_(select(affected.subquery().c.chat_id))
            | Chat.id.in_(select(ChatMember.chat_id).where(ChatMember.user_id == user_id))
        ).order_by(Chat.id)
        if lock:
            statement = statement.with_for_update()
        return set(await self.db.scalars(statement))

    async def account_removed(self, user_id: int) -> None:
        # The account removal service locks every affected conversation first.
        affected = self.account_affected(user_id)
        stmt = insert(Delivery).from_select(["chat_id", "message_id"], affected)
        await self.db.execute(
            stmt.on_conflict_do_update(
                index_elements=[Delivery.message_id],
                set_={"version": stmt.excluded.version},
            )
        )
        await self.db.execute(
            update(Delivery)
            .where(Delivery.sender_id == user_id)
            .values(sender_id=None, client_id=None)
        )
