"""Personal conversation favorites."""
import sqlalchemy as sa
from alembic import op

revision = "23_chat_favorites"
down_revision = "22_chat_archive"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_members", sa.Column("favorite", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM chat_members WHERE favorite)")):
        raise RuntimeError("Cannot downgrade: personal favorites would be lost")
    op.drop_column("chat_members", "favorite")
