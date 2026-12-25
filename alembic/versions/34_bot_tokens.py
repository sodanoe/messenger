"""Non-interactive bot identities and revocable scoped credentials."""
import sqlalchemy as sa
from alembic import op

revision = "34_bot_tokens"
down_revision = "33_server_roles"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("is_bot", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_check_constraint("ck_bot_not_admin", "users", "NOT is_bot OR NOT is_admin")
    op.create_table(
        "bot_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bot_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("token_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("prefix", sa.String(20), nullable=False),
        sa.Column("scope_mask", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("scope_mask BETWEEN 1 AND 7", name="ck_bot_token_scope"),
    )
    op.create_index("ix_bot_tokens_bot_id", "bot_tokens", ["bot_id", "id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE is_bot)")):
        raise RuntimeError("Cannot downgrade: bot identities would become human accounts")
    op.drop_table("bot_tokens")
    op.drop_constraint("ck_bot_not_admin", "users", type_="check")
    op.drop_column("users", "is_bot")
