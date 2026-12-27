"""Private second-factor state. Never serialize these models as user/profile data."""
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, Text, func, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TotpCredential(Base):
    __tablename__ = "user_totp"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    credential_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    revision: Mapped[str] = mapped_column(String(36), nullable=False)
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_step: Mapped[int] = mapped_column(BigInteger, nullable=False)
    __table_args__ = (
        CheckConstraint("last_step >= 0", name="ck_totp_last_step"),
    )


class TotpBackupCode(Base):
    __tablename__ = "totp_backup_codes"

    credential_id: Mapped[str] = mapped_column(
        ForeignKey("user_totp.credential_id", ondelete="CASCADE"), primary_key=True
    )
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TotpLoginTicket(Base):
    __tablename__ = "totp_login_tickets"

    # One short-lived exchange per account. A fresh password login replaces the
    # previous exchange. Credential FK cascades away tickets on a factor reset.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    credential_id: Mapped[str] = mapped_column(ForeignKey("user_totp.credential_id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[str] = mapped_column(String(36), nullable=False)
    password_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    auth_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    session_generation: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    audience: Mapped[str] = mapped_column(String(8), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    state: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", server_default="pending")
    issued_sid: Mapped[str | None] = mapped_column(String(36))
    __table_args__ = (
        CheckConstraint("failed_attempts BETWEEN 0 AND 5", name="ck_totp_ticket_attempts"),
        CheckConstraint("state IN ('pending','verified','issued','cancelled')", name="ck_totp_ticket_state"),
        CheckConstraint("(state = 'issued') = (issued_sid IS NOT NULL)", name="ck_totp_ticket_issued"),
        CheckConstraint("audience IN ('legacy','v1')", name="ck_totp_ticket_audience"),
        CheckConstraint("auth_epoch >= 0", name="ck_totp_ticket_epoch"),
    )


class TotpPending(Base):
    """Pending setup/rotation/recovery proof; never stores raw codes or seed."""
    __tablename__ = "totp_pending"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    purpose: Mapped[str] = mapped_column(String(12), nullable=False)
    old_id: Mapped[str | None] = mapped_column(String(36))
    old_revision: Mapped[str | None] = mapped_column(String(36))
    recovery_digest: Mapped[str | None] = mapped_column(String(64))
    parent_login_digest: Mapped[str | None] = mapped_column(String(64))
    sid: Mapped[str | None] = mapped_column(String(36))
    password_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    auth_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False)
    session_generation: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    audience: Mapped[str] = mapped_column(String(8), nullable=False)
    candidate_id: Mapped[str] = mapped_column(String(36), nullable=False)
    ciphertext: Mapped[str | None] = mapped_column(Text)
    backup_digests: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    __table_args__ = (
        CheckConstraint("purpose IN ('enable','replace','rotate','recovery')", name="ck_totp_pending_purpose"),
        CheckConstraint("(purpose = 'recovery') = (recovery_digest IS NOT NULL)", name="ck_totp_pending_recovery"),
        CheckConstraint("(purpose = 'recovery') = (parent_login_digest IS NOT NULL)", name="ck_totp_pending_parent"),
        UniqueConstraint("parent_login_digest", name="uq_totp_pending_parent_login_digest"),
        CheckConstraint("(purpose = 'recovery') = (sid IS NULL)", name="ck_totp_pending_sid"),
        CheckConstraint("(purpose = 'enable') = (old_id IS NULL AND old_revision IS NULL) AND (old_id IS NULL) = (old_revision IS NULL)", name="ck_totp_pending_old"),
        CheckConstraint("purpose <> 'rotate' OR candidate_id = old_id", name="ck_totp_pending_rotation"),
        CheckConstraint("json_array_length(backup_digests) = 10", name="ck_totp_pending_backup_count"),
        CheckConstraint("(purpose = 'rotate') = (ciphertext IS NULL)", name="ck_totp_pending_cipher"),
        CheckConstraint("failed_attempts BETWEEN 0 AND 5", name="ck_totp_pending_attempts"),
        CheckConstraint("audience IN ('legacy','v1')", name="ck_totp_pending_audience"),
    )


class TotpAudit(Base):
    """Owner-only security event history, with no secret or request data."""
    __tablename__ = "totp_audit"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())
    __table_args__ = (
        CheckConstraint("action IN ('enabled','disabled','replaced','backup_rotated','backup_used','recovery_replaced','recovery_disabled','owner_reset')", name="ck_totp_audit_action"),
    )
