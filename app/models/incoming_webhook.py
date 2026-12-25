"""A write-only key tied to one membership; removing that membership destroys it."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class IncomingWebhook(Base):
    __tablename__ = "incoming_webhooks"

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(nullable=False)
    bot_id: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(["chat_id", "bot_id"], ["chat_members.chat_id", "chat_members.user_id"],
                             name="fk_incoming_webhook_membership", ondelete="CASCADE"),
        Index("ix_incoming_webhooks_bot_id", "bot_id", "id"),
        Index("ix_incoming_webhooks_membership", "chat_id", "bot_id"),
    )
