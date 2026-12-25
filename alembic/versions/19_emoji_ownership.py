"""Track the uploader of new custom stickers; legacy stickers remain admin-managed."""
import sqlalchemy as sa
from alembic import op

revision = "19_emoji_ownership"
down_revision = "18_message_mentions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("custom_emojis", sa.Column("uploader_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_custom_emojis_uploader", "custom_emojis", "users", ["uploader_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_custom_emojis_uploader_id", "custom_emojis", ["uploader_id"])


def downgrade():
    op.drop_index("ix_custom_emojis_uploader_id", table_name="custom_emojis")
    op.drop_constraint("fk_custom_emojis_uploader", "custom_emojis", type_="foreignkey")
    op.drop_column("custom_emojis", "uploader_id")
