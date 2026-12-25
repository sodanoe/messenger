"""Private bookmarks for currently accessible messages."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SavedMessage(Base):
    __tablename__ = "saved_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(nullable=False)
    chat_id: Mapped[int] = mapped_column(nullable=False)
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "message_id", name="uq_saved_message_user"),
        ForeignKeyConstraint(["chat_id", "user_id"], ["chat_members.chat_id", "chat_members.user_id"],
                             name="fk_saved_message_membership", ondelete="CASCADE"),
        Index("ix_saved_messages_user_cursor", "user_id", "id"),
        Index("ix_saved_messages_membership", "chat_id", "user_id"),
        Index("ix_saved_messages_message", "message_id"),
    )
