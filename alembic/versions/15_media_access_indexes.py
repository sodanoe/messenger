"""Index paths and message attachments used by media permission checks."""

from alembic import op

revision = "15_media_access_indexes"
down_revision = "14_read_positions"
branch_labels = None
depends_on = None


INDEXES = (
    ("ix_media_files_path", "media_files", "path"),
    ("ix_chat_messages_media_id", "chat_messages", "media_id"),
    ("ix_user_avatars_path", "user_avatars", "path"),
    ("ix_chat_avatars_path", "chat_avatars", "path"),
)


def upgrade():
    for name, table, column in INDEXES:
        op.create_index(name, table, [column])


def downgrade():
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
