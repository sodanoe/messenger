"""Signed outgoing destinations; the delivery outbox contains IDs, not content."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class OutgoingWebhook(Base):
    __tablename__ = "outgoing_webhooks"

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(nullable=False)
    bot_id: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(64),nullable=False)
    target_url: Mapped[str] = mapped_column(String(1024),nullable=False)
    trigger: Mapped[str] = mapped_column(String(64),nullable=False)
    secret_encrypted: Mapped[str] = mapped_column(String(256),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    last_result: Mapped[str | None] = mapped_column(String(24),nullable=True)
    last_http_status: Mapped[int | None] = mapped_column(nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    dropped_count: Mapped[int] = mapped_column(server_default=text("0"),nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["chat_id","bot_id"],["chat_members.chat_id","chat_members.user_id"],name="fk_outgoing_webhook_membership",ondelete="CASCADE"),
        Index("ix_outgoing_webhooks_bot_id","bot_id","id"),
        Index("ix_outgoing_webhooks_membership","chat_id","bot_id"),
    )


class OutgoingDelivery(Base):
    __tablename__ = "outgoing_deliveries"

    id: Mapped[int] = mapped_column(primary_key=True)
    webhook_id: Mapped[int] = mapped_column(ForeignKey("outgoing_webhooks.id",ondelete="CASCADE"),nullable=False)
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id",ondelete="CASCADE"),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)
    attempts: Mapped[int] = mapped_column(server_default=text("0"),nullable=False)
    state: Mapped[str] = mapped_column(String(12),server_default="pending",nullable=False)
    __table_args__ = (
        UniqueConstraint("webhook_id","message_id",name="uq_outgoing_delivery_message"),
        CheckConstraint("state IN ('pending','sending','delivered','failed','cancelled')",name="ck_outgoing_delivery_state"),
        CheckConstraint("attempts BETWEEN 0 AND 3",name="ck_outgoing_delivery_attempts"),
        Index("ix_outgoing_delivery_ready","state","next_attempt_at","id"),
        Index("ix_outgoing_delivery_message","message_id"),
    )
