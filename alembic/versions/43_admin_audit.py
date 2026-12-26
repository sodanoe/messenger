"""Append-only administration history, no user-supplied strings or cascading keys."""
import sqlalchemy as sa
from alembic import op

revision = "43_admin_audit"
down_revision = "42_group_mentions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.Enum(
            "user.promote", "user.demote", "user.activate", "user.deactivate",
            "user.revoke_sessions", "user.issue_reset", "invite.create", "invite.revoke",
            "invite.delete", "invite.cleanup", "bot.create", "bot.activate", "bot.deactivate",
            "token.issue", "token.revoke", "incoming.issue", "incoming.revoke",
            "outgoing.issue", "outgoing.revoke", "storage.limit", "storage.reset", "media.update",
            "media.quarantine.request", "media.quarantine.result", "media.restore.request",
            "media.restore.result", "media.purge.request", "media.purge.result",
            name="ck_admin_audit_action", native_enum=False, create_constraint=True,
        ), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp(), nullable=False),
        sa.Column("bot_id", sa.Integer()),
        sa.Column("ttl_hours", sa.Integer()),
        sa.Column("deleted_count", sa.Integer()),
        sa.Column("max_upload_mb", sa.Integer()),
    )
    op.execute("""
        CREATE FUNCTION deny_admin_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Admin audit is append-only'; END; $$
    """)
    op.execute("""
        CREATE TRIGGER admin_audit_append_only BEFORE UPDATE OR DELETE OR TRUNCATE
        ON admin_audit FOR EACH STATEMENT EXECUTE FUNCTION deny_admin_audit_change()
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM admin_audit) THEN
                RAISE EXCEPTION 'Downgrade would discard administrative audit history';
            END IF;
        END $$;
    """)
    op.drop_table("admin_audit")
    op.execute("DROP FUNCTION deny_admin_audit_change()")
