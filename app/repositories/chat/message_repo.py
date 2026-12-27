from sqlalchemy import and_, case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.schemas.rich import RICH_FORMAT

from app.models import MediaFile, MessageThread, User
from app.models.chat import Chat, ChatMember, ChatMessage
from app.models.delivery import MessageDelivery
from app.models.saved_message import SavedMessage
from app.models.pinned_message import PinnedMessage


class MessageRepo:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        chat_id: int,
        sender_id: int,
        content_encrypted: str,
        media_id: int | None = None,
        reply_to_id: int | None = None,
        thread_root_id: int | None = None,
        group_mention: str | None = None,
    ) -> ChatMessage:
        msg = ChatMessage(
            created_at=func.clock_timestamp(),
            chat_id=chat_id,
            sender_id=sender_id,
            content_encrypted=content_encrypted,
            media_id=media_id,
            reply_to_id=reply_to_id,
            thread_root_id=thread_root_id,
            group_mention=group_mention,
        )
        self.db.add(msg)
        await self.db.flush()
        await self.db.refresh(msg)
        return msg

    async def get_by_id(self, message_id: int, *, include_rich: bool = False) -> ChatMessage | None:
        query = select(ChatMessage).where(ChatMessage.id == message_id)
        if include_rich:
            query = query.options(undefer(ChatMessage.rich_content_encrypted))
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def locate_visible(self, chat_id: int, message_id: int, user_id: int):
        """Resolve only a live message in a conversation the caller belongs to."""
        result = await self.db.execute(
            select(ChatMessage.id, ChatMessage.thread_root_id)
            .join(ChatMember, and_(ChatMember.chat_id == ChatMessage.chat_id, ChatMember.user_id == user_id))
            .where(ChatMessage.chat_id == chat_id, ChatMessage.id == message_id, ChatMessage.is_deleted.is_(False))
        )
        return result.one_or_none()

    async def get_by_ids(self, message_ids: list[int]) -> list[ChatMessage]:
        if not message_ids:
            return []
        result = await self.db.execute(
            select(ChatMessage).where(
                ChatMessage.id.in_(message_ids), ChatMessage.is_deleted.is_(False)
            )
        )
        return list(result.scalars().all())

    async def get_history_with_details(
        self,
        chat_id: int,
        cursor: int | None,
        limit: int = 50,
        *,
        ids: list[int] | None = None,
        timeline_only: bool = False,
        thread_root_id: int | None = None,
        viewer_id: int | None = None,
        include_rich: bool = True,
        rich_limit: int | None = None,
    ):
        """Получает историю сообщений со всеми связанными данными за 1 запрос (через JOIN)"""

        # Алиасы для reply-таблиц
        ReplyMessage = ChatMessage.__table__.alias("reply_msg")
        ReplyUser = User.__table__.alias("reply_user")
        ReplyMedia = MediaFile.__table__.alias("reply_media")

        query = (
            select(
                ChatMessage,
                MessageDelivery.version.label("delivery_version"),
                Chat.type.label("chat_type"),
                User.username.label("sender_username"),
                User.is_bot.label("sender_is_bot"),
                MediaFile.path.label("media_path"),
                MediaFile.original_name.label("media_name"),
                MediaFile.size.label("media_size"),
                ReplyMessage.c.id.label("reply_id"),
                ReplyMessage.c.content_encrypted.label("reply_content"),
                ReplyMessage.c.content_format.label("reply_content_format"),
                ReplyMessage.c.sender_id.label("reply_sender_id"),
                ReplyUser.c.username.label("reply_sender_username"),
                ReplyMedia.c.path.label("reply_media_path"),
                ReplyMedia.c.original_name.label("reply_media_name"),
                ReplyMedia.c.size.label("reply_media_size"),
            )
            .join(Chat, Chat.id == ChatMessage.chat_id)
            .outerjoin(MessageDelivery, MessageDelivery.message_id == ChatMessage.id)
            .outerjoin(User, ChatMessage.sender_id == User.id)
            .outerjoin(MediaFile, ChatMessage.media_id == MediaFile.id)
            .outerjoin(
                ReplyMessage,
                and_(
                    ChatMessage.reply_to_id == ReplyMessage.c.id,
                    ReplyMessage.c.chat_id == ChatMessage.chat_id,
                    ReplyMessage.c.is_deleted.is_(False),
                ),
            )
            .outerjoin(ReplyUser, ReplyMessage.c.sender_id == ReplyUser.c.id)
            .outerjoin(ReplyMedia, ReplyMessage.c.media_id == ReplyMedia.c.id)
        )

        filters = [ChatMessage.chat_id == chat_id, ChatMessage.is_deleted.is_(False)]
        if viewer_id is not None:
            # One independent membership probe; denied history cannot read
            # candidate IDs or their detail joins.
            membership = (
                select(1).select_from(ChatMember)
                .where(ChatMember.chat_id == chat_id, ChatMember.user_id == viewer_id)
                .correlate(None).exists()
            )
            filters.append(membership)
        if timeline_only:
            filters.append(ChatMessage.thread_root_id.is_(None))
        if thread_root_id is not None:
            filters.append(ChatMessage.thread_root_id == thread_root_id)
        if ids is not None:
            filters.append(ChatMessage.id.in_(ids))
        if cursor is not None:
            filters.append(ChatMessage.id < cursor)

        query = query.where(*filters)
        if include_rich:
            query = query.options(undefer(ChatMessage.rich_content_encrypted))
        if rich_limit is not None:
            if not include_rich or ids is not None or rich_limit < 1:
                raise ValueError("Invalid rich page budget")
            # Admit a prefix before fetching ciphertext or assembling rows.
            # A single SQL snapshot avoids stale sizes/content during edits.
            candidates = (
                select(ChatMessage.id, case((ChatMessage.content_format == RICH_FORMAT, 1), else_=0).label("rich_charge"))
                .where(*filters).order_by(ChatMessage.id.desc()).limit(limit)
                .cte("message_page_candidates")
            )
            ranked = (
                select(
                    candidates.c.id,
                    func.sum(candidates.c.rich_charge).over(order_by=candidates.c.id.desc(), rows=(None, 0)).label("rich_count"),
                    func.count().over().label("candidate_total"),
                ).cte("message_page_budget")
            )
            query = (query.join(ranked, ranked.c.id == ChatMessage.id)
                     .add_columns(ranked.c.candidate_total)
                     .where(ranked.c.rich_count <= rich_limit))
        query = query.order_by(ChatMessage.id.desc()).limit(limit)

        result = await self.db.execute(query)
        return result.all()

    async def rich_ids(self, chat_id: int, user_id: int, ids: list[int]) -> set[int] | None:
        if not ids:
            return set()
        membership = select(1).select_from(ChatMember).where(
            ChatMember.chat_id == chat_id, ChatMember.user_id == user_id,
        ).correlate(None).exists()
        # Distinguish no rich rows from a membership denial in the same SQL
        # snapshot, otherwise leave/rejoin could bypass the subsequent budget.
        allowed, rich = (await self.db.execute(select(
            membership.label("authorized"), func.array_agg(ChatMessage.id),
        ).where(
            ChatMessage.chat_id == chat_id, ChatMessage.id.in_(ids),
            ChatMessage.is_deleted.is_(False), ChatMessage.content_format == RICH_FORMAT, membership,
        ))).one()
        return set(rich or ()) if allowed else None

    async def list_threads(self, chat_id: int, viewer_id: int, cursor: int | None, limit: int):
        query = (
            select(MessageThread.root_id, func.count(ChatMessage.id), func.max(ChatMessage.id))
            .join(ChatMessage, and_(
                ChatMessage.chat_id == MessageThread.chat_id,
                ChatMessage.thread_root_id == MessageThread.root_id,
                ChatMessage.is_deleted.is_(False),
            ))
            .join(ChatMember, and_(ChatMember.chat_id == MessageThread.chat_id, ChatMember.user_id == viewer_id))
            .where(MessageThread.chat_id == chat_id)
            .group_by(MessageThread.root_id)
        )
        if cursor is not None:
            query = query.where(MessageThread.root_id < cursor)
        return (await self.db.execute(query.order_by(MessageThread.root_id.desc()).limit(limit))).all()

    async def thread_counts(self, chat_id: int, root_ids: list[int]) -> dict[int, int]:
        if not root_ids:
            return {}
        rows = (await self.db.execute(
            select(MessageThread.root_id, func.count(ChatMessage.id))
            .outerjoin(ChatMessage, and_(
                ChatMessage.chat_id == MessageThread.chat_id,
                ChatMessage.thread_root_id == MessageThread.root_id,
                ChatMessage.is_deleted.is_(False),
            ))
            .where(MessageThread.chat_id == chat_id, MessageThread.root_id.in_(root_ids))
            .group_by(MessageThread.root_id)
        )).all()
        return dict(rows)

    async def soft_delete(self, message_id: int) -> None:
        await self.db.execute(
            update(ChatMessage)
            .where(ChatMessage.id == message_id)
            .values(is_deleted=True)
        )
        await self.db.execute(delete(SavedMessage).where(SavedMessage.message_id == message_id))
        await self.db.execute(delete(PinnedMessage).where(PinnedMessage.message_id == message_id))

    async def update_content(self, message_id, content_encrypted) -> None:
        await self.db.execute(
            update(ChatMessage)
            .where(ChatMessage.id == message_id)
            .values(content_encrypted=content_encrypted)
        )
