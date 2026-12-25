"""Stable thread anchors over messages in the same conversation."""

from sqlalchemy import Boolean, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MessageThread(Base):
    __tablename__ = "message_threads"

    # Root message IDs exist globally. Retain the anchor if the root author
    # deletes their account, so other users' replies are not orphaned/deleted.
    root_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), nullable=False)
    __table_args__ = (UniqueConstraint("chat_id", "root_id", name="uq_thread_chat_root"),)


class ThreadFollow(Base):
    __tablename__ = "thread_follows"

    user_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    root_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    chat_id: Mapped[int] = mapped_column(nullable=False)
    following: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    # A monotonic message ID, deliberately not an FK: deleted replies must not rewind reads.
    last_read_reply_id: Mapped[int | None] = mapped_column(nullable=True)
    __table_args__ = (
        Index("ix_thread_follows_membership", "chat_id", "user_id"),
        Index("ix_thread_follows_anchor", "chat_id", "root_id"),
        ForeignKeyConstraint(["chat_id", "root_id"], ["message_threads.chat_id", "message_threads.root_id"],
                             name="fk_thread_follow_anchor", ondelete="CASCADE"),
        ForeignKeyConstraint(["chat_id", "user_id"], ["chat_members.chat_id", "chat_members.user_id"],
                             name="fk_thread_follow_membership", ondelete="CASCADE"),
    )
