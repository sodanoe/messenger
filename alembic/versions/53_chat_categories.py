"""Add optional private sidebar categories and their account revision."""
import sqlalchemy as sa
from alembic import op

revision = "53_chat_categories"
down_revision = "52_web_push_subscriptions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "chat_category_layouts",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("revision", sa.Uuid(), nullable=False),
    )
    op.create_table(
        "chat_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("name_key", sa.String(160), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.UniqueConstraint("user_id", "id", name="uq_chat_category_owner_id"),
        sa.UniqueConstraint("user_id", "name_key", name="uq_chat_category_owner_name"),
        sa.UniqueConstraint("user_id", "position", name="uq_chat_category_owner_position",
                            deferrable=True, initially="DEFERRED"),
        sa.CheckConstraint("position BETWEEN 0 AND 29", name="ck_chat_category_position"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 40", name="ck_chat_category_name"),
    )
    op.add_column("chat_members", sa.Column("category_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_chat_member_category_owner", "chat_members", "chat_categories",
                          ["user_id", "category_id"], ["user_id", "id"])
    op.create_index("ix_chat_members_category_owner", "chat_members", ["user_id", "category_id"])


def downgrade():
    # A downgrade would silently destroy user-authored categories and their
    # assignments. Restore a matching pre-migration backup instead.
    raise RuntimeError("Chat categories migration is irreversible")
