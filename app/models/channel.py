"""A team channel extends an existing group chat; membership is shared."""

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Channel(Base):
    __tablename__ = "channels"

    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True)
    # RESTRICT prevents an orphaned channel if account deletion races creation
    # or ownership transfer. Users can transfer ownership or delete the channel.
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", name="fk_channels_owner_id"), nullable=False, index=True
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    visibility: Mapped[str] = mapped_column(String(7), nullable=False)
    posting_policy: Mapped[str] = mapped_column(String(4), nullable=False, default="open", server_default="open")
    description: Mapped[str] = mapped_column(String(512), nullable=False, default="")

    __table_args__ = (
        CheckConstraint("posting_policy IN ('open', 'news')", name="ck_channels_posting_policy"),
        CheckConstraint("visibility IN ('public', 'private')", name="ck_channels_visibility"),
        CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$'", name="ck_channels_slug"),
        # Private slugs deliberately needn't be unique. A public creation
        # conflict must not reveal that a hidden private channel exists.
        Index("uq_channels_public_slug", "slug", unique=True, postgresql_where=text("visibility = 'public'")),
    )
