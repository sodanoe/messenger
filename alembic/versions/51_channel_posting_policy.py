"""Add optional news-channel posting policy; existing memberships remain open."""
import sqlalchemy as sa
from alembic import op

revision = "51_channel_posting_policy"
down_revision = "50_message_attachments"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("channels", sa.Column("posting_policy", sa.String(4), nullable=False, server_default="open"))
    op.create_check_constraint("ck_channels_posting_policy", "channels", "posting_policy IN ('open', 'news')")
    op.add_column("chat_members", sa.Column("channel_author", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("chat_members", "channel_author")
    op.drop_constraint("ck_channels_posting_policy", "channels", type_="check")
    op.drop_column("channels", "posting_policy")
