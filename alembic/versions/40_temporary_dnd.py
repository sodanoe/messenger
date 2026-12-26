"""Private temporary silence without changing delivery or unread state."""
import sqlalchemy as sa
from alembic import op

revision = "40_temporary_dnd"
down_revision = "39_media_blobs"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("dnd_until", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE dnd_until > now())")):
        raise RuntimeError("Cannot downgrade: active Do Not Disturb periods would be lost")
    op.drop_column("users", "dnd_until")
