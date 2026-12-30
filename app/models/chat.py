import enum
from datetime import datetime
from typing import TYPE_CHECKING, Optional
from uuid import UUID

if TYPE_CHECKING:
    from app.models.media_file import MediaFile
    from app.models.user import User


from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.rich_constraints import RICH_PAIR_CHECK


class ChatType(str, enum.Enum):
    direct = "direct"
    group = "group"


class ChatRole(str, enum.Enum):
    admin = "admin"
    member = "member"


class CustomEmoji(Base):
    __tablename__ = "custom_emojis"

    id: Mapped[int] = mapped_column(primary_key=True)
    shortcode: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    file_location: Mapped[str] = mapped_column(String(256), nullable=False)
    uploader_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL", name="fk_custom_emojis_uploader"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Chat(Base):
    __tablename__ = "chats"

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[ChatType] = mapped_column(
        Enum(ChatType, name="chat_type"), default=ChatType.direct, nullable=False
    )
    name: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )  # только для групп
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    __table_args__ = (CheckConstraint("type = 'group' OR NOT archived", name="ck_chat_archive_group"),)

    # ORM relationships
    members: Mapped[list["ChatMember"]] = relationship(
        back_populates="chat",
        lazy="raise",
        cascade="all, delete-orphan",
    )
    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="chat",
        lazy="raise",
        cascade="all, delete-orphan",
    )


class ChatMember(Base):
    __tablename__ = "chat_members"

    # An explicit channel author grant belongs to this membership, not the user.
    channel_author: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # A position, not a reference: deleting the message must not roll it back.
    last_read_message_id: Mapped[int | None] = mapped_column(nullable=True)
    # Personal sidebar visibility, not membership or history access.
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    notifications_muted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # One optional category owned by this member, not the conversation.
    category_id: Mapped[int | None] = mapped_column(nullable=True)
    # A rotating personal marker, never a backward-moving read position.
    manual_unread_token: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(
        ForeignKey("chats.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[ChatRole] = mapped_column(
        Enum(ChatRole, name="chat_role"), default=ChatRole.member, nullable=False
    )
    __table_args__ = (
        UniqueConstraint("chat_id", "user_id", name="uq_chat_member"),
        ForeignKeyConstraint(["user_id", "category_id"], ["chat_categories.user_id", "chat_categories.id"],
                             name="fk_chat_member_category_owner"),
        Index("ix_chat_members_user_id", "user_id"),
        Index("ix_chat_members_category_owner", "user_id", "category_id"),
    )

    # ORM relationships
    chat: Mapped["Chat"] = relationship(back_populates="members", lazy="raise")
    user: Mapped["User"] = relationship(foreign_keys=[user_id], lazy="raise")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)

    chat_id: Mapped[int] = mapped_column(
        ForeignKey("chats.id", ondelete="CASCADE"), nullable=False
    )

    sender_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    content_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    content_format: Mapped[str] = mapped_column(String(16), nullable=False, default="markdown-v1", server_default="markdown-v1")
    # Projection-only readers must never pull large TOAST documents implicitly.
    rich_content_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True, deferred=True, deferred_raiseload=True)

    media_id: Mapped[int | None] = mapped_column(
        ForeignKey("media_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Ответ на сообщение (self-referential)
    reply_to_id: Mapped[int | None] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="SET NULL"),
        nullable=True,
    )

    thread_root_id: Mapped[int | None] = mapped_column(nullable=True)
    group_mention: Mapped[str | None] = mapped_column(String(7), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now(), nullable=True
    )

    is_deleted: Mapped[bool] = mapped_column(default=False, nullable=False)

    # ORM relationships
    # lazy='raise' — защита от случайного N+1 в async контексте.
    # Всегда используй joinedload() / selectinload() явно в запросе.
    chat: Mapped["Chat"] = relationship(back_populates="messages", lazy="raise")
    sender: Mapped["User"] = relationship(foreign_keys=[sender_id], lazy="raise")
    media: Mapped[Optional["MediaFile"]] = relationship(
        foreign_keys=[media_id], lazy="raise"
    )
    reply_to: Mapped[Optional["ChatMessage"]] = relationship(
        foreign_keys=[reply_to_id],
        remote_side="ChatMessage.id",
        lazy="raise",
    )

    __table_args__ = (
        CheckConstraint(RICH_PAIR_CHECK, name="ck_chat_message_rich_pair"),
        Index("ix_chat_messages_rich_id", "id", postgresql_where=rich_content_encrypted.is_not(None)),
        CheckConstraint("group_mention IS NULL OR group_mention IN ('channel', 'here')", name="ck_chat_message_group_mention"),
        Index("ix_chat_messages_chat_id", "chat_id"),
        Index("ix_messages_chat_thread_id", "chat_id", "thread_root_id", "id"),
        ForeignKeyConstraint(
            ["chat_id", "thread_root_id"], ["message_threads.chat_id", "message_threads.root_id"],
            name="fk_message_thread_chat_root", ondelete="CASCADE",
        ),
    )


class ChatMessageReaction(Base):
    __tablename__ = "chat_message_reactions"  # новое имя

    id: Mapped[int] = mapped_column(primary_key=True)

    message_id: Mapped[int] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="CASCADE"),
        nullable=False,  # новая таблица
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    emoji: Mapped[str] = mapped_column(String(32), nullable=False)
    custom_emoji_id: Mapped[int | None] = mapped_column(
        ForeignKey("custom_emojis.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "message_id", "user_id", "emoji", name="uq_chat_reaction_per_user"
        ),
        Index("ix_chat_reactions_message_id", "message_id"),
    )
