"""Ordered additional album images; legacy primary image stays on ChatMessage."""
from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MessageAttachment(Base):
    __tablename__ = "message_attachments"
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    media_id: Mapped[int] = mapped_column(ForeignKey("media_files.id", ondelete="CASCADE"), nullable=False)
    __table_args__ = (
        CheckConstraint("position BETWEEN 1 AND 9", name="ck_message_attachment_position"),
        UniqueConstraint("message_id", "media_id", name="uq_message_attachment_media"),
        Index("ix_message_attachments_media_id", "media_id"),
    )
