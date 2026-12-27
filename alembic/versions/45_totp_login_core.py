"""Durable private TOTP login state. No enrollment in this revision."""
import sqlalchemy as sa
from alembic import op

revision = "45_totp_login_core"
down_revision = "44_video_posters"
branch_labels = None
depends_on = None


def upgrade():
    # Deliberately break old binaries at SQL auth boundary, even if an
    # operator starts them without passing the candidate readiness gate.
    op.alter_column("users", "password_hash", new_column_name="password_hash_mfa")
    # Machine auth uses this join predicate even when it does not read passwords.
    op.alter_column("users", "is_bot", new_column_name="is_bot_mfa")
    op.add_column("users", sa.Column("auth_epoch", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_check_constraint("ck_user_auth_epoch", "users", "auth_epoch >= 0")
    op.create_table(
        "user_totp",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("credential_id", sa.String(36), nullable=False, unique=True),
        sa.Column("revision", sa.String(36), nullable=False),
        sa.Column("ciphertext", sa.Text(), nullable=False),
        sa.Column("enabled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_step", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("last_step >= 0", name="ck_totp_last_step"),
    )
    op.create_table(
        "totp_backup_codes",
        sa.Column("credential_id", sa.String(36), sa.ForeignKey("user_totp.credential_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "totp_login_tickets",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("digest", sa.String(64), nullable=False, unique=True),
        sa.Column("credential_id", sa.String(36), sa.ForeignKey("user_totp.credential_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.String(36), nullable=False),
        sa.Column("password_fingerprint", sa.String(64), nullable=False),
        sa.Column("auth_epoch", sa.BigInteger(), nullable=False),
        sa.Column("session_generation", sa.String(64), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("audience", sa.String(8), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("issued_sid", sa.String(36), nullable=True),
        sa.CheckConstraint("failed_attempts BETWEEN 0 AND 5", name="ck_totp_ticket_attempts"),
        sa.CheckConstraint("state IN ('pending','verified','issued','cancelled')", name="ck_totp_ticket_state"),
        sa.CheckConstraint("(state = 'issued') = (issued_sid IS NOT NULL)", name="ck_totp_ticket_issued"),
        sa.CheckConstraint("audience IN ('legacy','v1')", name="ck_totp_ticket_audience"),
        sa.CheckConstraint("auth_epoch >= 0", name="ck_totp_ticket_epoch"),
    )
    op.create_index("ix_totp_login_tickets_expires_at", "totp_login_tickets", ["expires_at"])


def downgrade():
    op.execute("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
    op.execute("LOCK TABLE user_totp IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM user_totp) THEN
        RAISE EXCEPTION 'Downgrade would bypass active TOTP credentials';
      END IF;
    END $$;""")
    op.drop_table("totp_login_tickets")
    op.drop_table("totp_backup_codes")
    op.drop_table("user_totp")
    op.drop_constraint("ck_user_auth_epoch", "users", type_="check")
    op.drop_column("users", "auth_epoch")
    op.alter_column("users", "is_bot_mfa", new_column_name="is_bot")
    op.alter_column("users", "password_hash_mfa", new_column_name="password_hash")
