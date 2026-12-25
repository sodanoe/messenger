"""Signed outgoing webhooks and bounded durable delivery outbox."""
import sqlalchemy as sa
from alembic import op

revision = "36_outgoing_webhooks"
down_revision = "35_incoming_webhooks"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "outgoing_webhooks",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("chat_id",sa.Integer(),nullable=False),
        sa.Column("bot_id",sa.Integer(),nullable=False),
        sa.Column("name",sa.String(64),nullable=False),
        sa.Column("target_url",sa.String(1024),nullable=False),
        sa.Column("trigger",sa.String(64),nullable=False),
        sa.Column("secret_encrypted",sa.String(256),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("revoked_at",sa.DateTime(timezone=True),nullable=True),
        sa.Column("last_result",sa.String(24),nullable=True),
        sa.Column("last_http_status",sa.Integer(),nullable=True),
        sa.Column("last_attempt_at",sa.DateTime(timezone=True),nullable=True),
        sa.Column("dropped_count",sa.Integer(),server_default="0",nullable=False),
        sa.ForeignKeyConstraint(["chat_id","bot_id"],["chat_members.chat_id","chat_members.user_id"],name="fk_outgoing_webhook_membership",ondelete="CASCADE"),
    )
    op.create_index("ix_outgoing_webhooks_bot_id","outgoing_webhooks",["bot_id","id"])
    op.create_index("ix_outgoing_webhooks_membership","outgoing_webhooks",["chat_id","bot_id"])
    op.create_table(
        "outgoing_deliveries",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("webhook_id",sa.Integer(),sa.ForeignKey("outgoing_webhooks.id",ondelete="CASCADE"),nullable=False),
        sa.Column("message_id",sa.Integer(),sa.ForeignKey("chat_messages.id",ondelete="CASCADE"),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column("next_attempt_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column("attempts",sa.Integer(),server_default="0",nullable=False),
        sa.Column("state",sa.String(12),server_default="pending",nullable=False),
        sa.UniqueConstraint("webhook_id","message_id",name="uq_outgoing_delivery_message"),
        sa.CheckConstraint("state IN ('pending','sending','delivered','failed','cancelled')",name="ck_outgoing_delivery_state"),
        sa.CheckConstraint("attempts BETWEEN 0 AND 3",name="ck_outgoing_delivery_attempts"),
    )
    op.create_index("ix_outgoing_delivery_ready","outgoing_deliveries",["state","next_attempt_at","id"])
    op.create_index("ix_outgoing_delivery_message","outgoing_deliveries",["message_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM outgoing_webhooks)")):
        raise RuntimeError("Cannot downgrade: outgoing webhook configuration would be lost")
    op.drop_table("outgoing_deliveries")
    op.drop_table("outgoing_webhooks")
