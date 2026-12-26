"""Persist resolved mention identity independently of later username changes."""

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MessageMention(Base):
    __tablename__ = "message_mentions"

    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    __table_args__ = (Index("ix_message_mentions_user_message", "user_id", "message_id"),)


class GroupMentionRecipient(Base):
    """Private send-time snapshot, scoped to this membership, not future joins."""

    __tablename__ = "group_mention_recipients"

    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"), primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("chat_members.id", ondelete="CASCADE"), primary_key=True)
    __table_args__ = (Index("ix_group_mention_member_message", "member_id", "message_id"),)
