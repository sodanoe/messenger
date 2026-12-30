"""Private push outbox: durable identifiers and retry state, never message text."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PushDelivery(Base):
    __tablename__ = "push_deliveries"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subscription_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("push_subscriptions.id", ondelete="CASCADE"), nullable=False,
    )
    subscription_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    state: Mapped[str] = mapped_column(String(12), default="pending", server_default="pending", nullable=False)

    __table_args__ = (
        UniqueConstraint("subscription_id", "message_id", name="uq_push_delivery_message"),
        CheckConstraint("subscription_generation >= 1", name="ck_push_delivery_generation"),
        CheckConstraint("attempts BETWEEN 0 AND 3", name="ck_push_delivery_attempts"),
        CheckConstraint("state IN ('pending','sending','delivered','failed','cancelled')", name="ck_push_delivery_state"),
        Index("ix_push_delivery_claim", "state", "next_attempt_at", "id"),
        Index("ix_push_delivery_message", "message_id"),
    )
