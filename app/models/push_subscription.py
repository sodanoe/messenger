"""Opaque current-device Web Push subscription; no preview content."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    endpoint_digest: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    subscription_cipher: Mapped[str] = mapped_column(Text, nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    factor_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    generation: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("generation >= 1", name="ck_push_subscription_generation"),
        Index("ix_push_subscriptions_user_id", "user_id"),
        Index("ix_push_subscriptions_expires_at", "expires_at"),
    )
