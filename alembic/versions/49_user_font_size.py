"""Account-wide font size; retain default for existing profiles."""
import sqlalchemy as sa
from alembic import op

revision = "49_user_font_size"
down_revision = "48_rich_message_content"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("font_size", sa.String(8), nullable=False, server_default="default"))
    op.create_check_constraint("ck_user_font_size", "users", "font_size IN ('default', 'smaller', 'smallest')")


def downgrade():
    op.drop_constraint("ck_user_font_size", "users", type_="check")
    op.drop_column("users", "font_size")
