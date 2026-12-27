"""Private TOTP enrollment and last-code recovery state."""
import sqlalchemy as sa
from alembic import op

revision = "46_totp_management"
down_revision = "45_totp_login_core"
branch_labels = None
depends_on = None


# Fixed historical values; migrations must not import mutable ORM enums.
_OLD_AUDIT = (
    "user.promote", "user.demote", "user.activate", "user.deactivate",
    "user.revoke_sessions", "user.issue_reset", "invite.create", "invite.revoke",
    "invite.delete", "invite.cleanup", "bot.create", "bot.activate", "bot.deactivate",
    "token.issue", "token.revoke", "incoming.issue", "incoming.revoke",
    "outgoing.issue", "outgoing.revoke", "storage.limit", "storage.reset", "media.update",
    "media.quarantine.request", "media.quarantine.result", "media.restore.request",
    "media.restore.result", "media.purge.request", "media.purge.result",
)


def _audit_constraint(actions):
    op.drop_constraint("ck_admin_audit_action", "admin_audit", type_="check")
    op.create_check_constraint("ck_admin_audit_action", "admin_audit", sa.column("action").in_(actions))


def upgrade():
    _audit_constraint(_OLD_AUDIT + ("user.mfa_owner_recover",))
    op.create_table(
        "totp_pending",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("digest", sa.String(64), nullable=False, unique=True),
        sa.Column("purpose", sa.String(12), nullable=False),
        sa.Column("old_id", sa.String(36)), sa.Column("old_revision", sa.String(36)),
        sa.Column("recovery_digest", sa.String(64)), sa.Column("sid", sa.String(36)),
        sa.Column("password_fingerprint", sa.String(64), nullable=False),
        sa.Column("auth_epoch", sa.BigInteger(), nullable=False), sa.Column("session_generation", sa.String(64), nullable=False),
        sa.Column("role", sa.String(16), nullable=False), sa.Column("audience", sa.String(8), nullable=False),
        sa.Column("candidate_id", sa.String(36), nullable=False), sa.Column("ciphertext", sa.Text()),
        sa.Column("backup_digests", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("purpose IN ('enable','replace','rotate','recovery')", name="ck_totp_pending_purpose"),
        sa.CheckConstraint("(purpose = 'recovery') = (recovery_digest IS NOT NULL)", name="ck_totp_pending_recovery"),
        sa.CheckConstraint("(purpose = 'recovery') = (sid IS NULL)", name="ck_totp_pending_sid"),
        sa.CheckConstraint("(purpose = 'enable') = (old_id IS NULL AND old_revision IS NULL) AND (old_id IS NULL) = (old_revision IS NULL)", name="ck_totp_pending_old"),
        sa.CheckConstraint("purpose <> 'rotate' OR candidate_id = old_id", name="ck_totp_pending_rotation"),
        sa.CheckConstraint("json_array_length(backup_digests) = 10", name="ck_totp_pending_backup_count"),
        sa.CheckConstraint("(purpose = 'rotate') = (ciphertext IS NULL)", name="ck_totp_pending_cipher"),
        sa.CheckConstraint("failed_attempts BETWEEN 0 AND 5", name="ck_totp_pending_attempts"),
        sa.CheckConstraint("audience IN ('legacy','v1')", name="ck_totp_pending_audience"),
    )
    op.create_index("ix_totp_pending_expires_at", "totp_pending", ["expires_at"])
    op.create_table(
        "totp_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.clock_timestamp()),
        sa.CheckConstraint("action IN ('enabled','disabled','replaced','backup_rotated','backup_used','recovery_replaced','recovery_disabled','owner_reset')", name="ck_totp_audit_action"),
    )
    op.create_index("ix_totp_audit_user_id", "totp_audit", ["user_id"])


def downgrade():
    op.execute("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
    op.execute("LOCK TABLE user_totp IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM user_totp) THEN
        RAISE EXCEPTION 'Downgrade would remove active TOTP management';
      END IF;
      IF EXISTS (SELECT 1 FROM totp_audit) THEN
        RAISE EXCEPTION 'Downgrade would discard TOTP audit history';
      END IF;
    END $$;""")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM admin_audit WHERE action = 'user.mfa_owner_recover') THEN
        RAISE EXCEPTION 'Downgrade would discard operator recovery audit history';
      END IF;
    END $$;""")
    _audit_constraint(_OLD_AUDIT)
    op.drop_table("totp_audit")
    op.drop_table("totp_pending")
