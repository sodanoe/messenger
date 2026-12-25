"""Stable thread anchors over messages in the same conversation."""

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MessageThread(Base):
    __tablename__ = "message_threads"

    # Root message IDs exist globally. Retain the anchor if the root author
    # deletes their account, so other users' replies are not orphaned/deleted.
    root_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), nullable=False)
    __table_args__ = (UniqueConstraint("chat_id", "root_id", name="uq_thread_chat_root"),)
