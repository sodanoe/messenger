from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, SmallInteger, String, false, func, true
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
    password_hash: Mapped[str] = mapped_column("password_hash_mfa", String(256), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Durable floor for every account-wide session revocation. Keep the name
    # (and signed factor_epoch claim) for existing schema/wire compatibility.
    factor_session_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")

    # Invalidates password-verified login challenges across durable auth changes.
    auth_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")

    # Real connection activity, separate from the legacy profile-update last_seen.
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    show_last_seen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    font_size: Mapped[str] = mapped_column(String(8), nullable=False, default="default", server_default="default")

    # Null means the backend has not received a preference yet (legacy clients).
    notification_level: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Absolute UTC expiry; does not affect message delivery/read state.
    dnd_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Daily wall-clock quiet hours in an explicit IANA time zone; all or none.
    dnd_schedule_start: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    dnd_schedule_end: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    dnd_schedule_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Durable actor-only security notices; never contain the recovery code.
    recovery_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The configured primary administrator is always protected separately.
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    is_bot: Mapped[bool] = mapped_column("is_bot_mfa", Boolean, nullable=False, default=False, server_default=false())
    __table_args__ = (
        CheckConstraint("auth_epoch >= 0", name="ck_user_auth_epoch"),
        CheckConstraint("factor_session_epoch >= 0", name="ck_user_factor_session_epoch"),
        CheckConstraint(
            "(dnd_schedule_start IS NULL AND dnd_schedule_end IS NULL AND dnd_schedule_timezone IS NULL) OR "
            "(dnd_schedule_start IS NOT NULL AND dnd_schedule_end IS NOT NULL AND dnd_schedule_timezone IS NOT NULL "
            "AND dnd_schedule_start BETWEEN 0 AND 1439 AND dnd_schedule_end BETWEEN 0 AND 1439 "
            "AND dnd_schedule_start <> dnd_schedule_end AND length(dnd_schedule_timezone) > 0)",
            name="ck_user_dnd_schedule",
        ),
        CheckConstraint("NOT is_bot_mfa OR NOT is_admin", name="ck_bot_not_admin"),
        CheckConstraint("font_size IN ('default', 'smaller', 'smallest')", name="ck_user_font_size"),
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
