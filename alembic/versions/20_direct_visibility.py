"""Add per-member sidebar visibility without changing access or history."""
import sqlalchemy as sa
from alembic import op

revision = "20_direct_visibility"
down_revision = "19_emoji_ownership"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "chat_members",
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade():
    op.drop_column("chat_members", "hidden")
