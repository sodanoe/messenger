"""One-way, conversation-bound webhook credentials."""
import sqlalchemy as sa
from alembic import op

revision = "35_incoming_webhooks"
down_revision = "34_bot_tokens"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "incoming_webhooks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chat_id", sa.Integer(), nullable=False),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("token_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("prefix", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["chat_id", "bot_id"], ["chat_members.chat_id", "chat_members.user_id"],
                                name="fk_incoming_webhook_membership", ondelete="CASCADE"),
    )
    op.create_index("ix_incoming_webhooks_bot_id", "incoming_webhooks", ["bot_id", "id"])
    op.create_index("ix_incoming_webhooks_membership", "incoming_webhooks", ["chat_id", "bot_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM incoming_webhooks)")):
        raise RuntimeError("Cannot downgrade: incoming webhook configuration would be lost")
    op.drop_table("incoming_webhooks")
