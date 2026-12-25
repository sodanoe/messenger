"""Add public/private channels without changing existing direct/group chats."""

import sqlalchemy as sa
from alembic import op

revision = "16_channels"
down_revision = "15_media_access_indexes"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "channels",
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT", name="fk_channels_owner_id"), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("visibility", sa.String(7), nullable=False),
        sa.Column("description", sa.String(512), nullable=False),
        sa.CheckConstraint("visibility IN ('public', 'private')", name="ck_channels_visibility"),
        sa.CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$'", name="ck_channels_slug"),
    )
    op.create_index("ix_channels_owner_id", "channels", ["owner_id"])
    op.create_index("uq_channels_public_slug", "channels", ["slug"], unique=True, postgresql_where=sa.text("visibility = 'public'"))


def downgrade():
    # Refuse to silently erase channel metadata for a populated installation.
    if op.get_bind().execute(sa.text("SELECT EXISTS (SELECT 1 FROM channels)")).scalar():
        raise RuntimeError("Cannot downgrade populated channels; use a pre-upgrade backup")
    op.drop_table("channels")
