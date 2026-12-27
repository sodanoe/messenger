"""Server audit history survives account and invitation deletion. Target 0 is server-wide."""
from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import DateTime, Enum, event, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

AuditAction = Literal[
    "user.promote", "user.demote", "user.activate", "user.deactivate",
    "user.revoke_sessions", "user.issue_reset", "user.mfa_owner_recover", "invite.create", "invite.revoke",
    "invite.delete", "invite.cleanup", "bot.create", "bot.activate", "bot.deactivate",
    "token.issue", "token.revoke", "incoming.issue", "incoming.revoke",
    "outgoing.issue", "outgoing.revoke", "storage.limit", "storage.reset", "media.update",
    "media.quarantine.request", "media.quarantine.result", "media.restore.request",
    "media.restore.result", "media.purge.request", "media.purge.result",
]


class AdminAudit(Base):
    __tablename__ = "admin_audit"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int]
    action: Mapped[str] = mapped_column(Enum(
        *get_args(AuditAction), name="ck_admin_audit_action", native_enum=False,
        create_constraint=True, validate_strings=True,
    ))
    target_id: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    bot_id: Mapped[int | None]
    ttl_hours: Mapped[int | None]
    deleted_count: Mapped[int | None]
    max_upload_mb: Mapped[int | None]


@event.listens_for(AdminAudit.__table__, "after_create")
def protect_history(table, connection, **kwargs):
    if connection.dialect.name == "postgresql":
        connection.exec_driver_sql("""
            CREATE FUNCTION deny_admin_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Admin audit is append-only'; END; $$
        """)
        connection.exec_driver_sql("""
            CREATE TRIGGER admin_audit_append_only BEFORE UPDATE OR DELETE OR TRUNCATE
            ON admin_audit FOR EACH STATEMENT EXECUTE FUNCTION deny_admin_audit_change()
        """)
