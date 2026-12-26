from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, String, false, func, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.chat import ChatMessage


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Real connection activity, separate from the legacy profile-update last_seen.
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    show_last_seen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    # Null means the backend has not received a preference yet (legacy clients).
    notification_level: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Absolute UTC expiry; does not affect message delivery/read state.
    dnd_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Durable actor-only security notices; never contain the recovery code.
    recovery_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The configured primary administrator is always protected separately.
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    is_bot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    __table_args__ = (
        CheckConstraint("NOT is_bot OR NOT is_admin", name="ck_bot_not_admin"),
        CheckConstraint("notification_level IN ('all', 'mentions', 'off')", name="ck_user_notification_level"),
        CheckConstraint("(is_active AND deactivated_at IS NULL) OR (NOT is_active AND deactivated_at IS NOT NULL)", name="ck_user_activation_state"),
        CheckConstraint("NOT is_admin OR is_active", name="ck_delegated_admin_active"),
    )

    # ORM relationships (back_populates для двусторонней навигации)
    sent_messages: Mapped[list["ChatMessage"]] = relationship(
        foreign_keys="ChatMessage.sender_id",
        back_populates="sender",
        lazy="raise",
        passive_deletes=True,
    )
