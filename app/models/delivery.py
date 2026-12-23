"""One position per changed message, including tombstones."""

from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MessageDelivery(Base):
    __tablename__ = "message_delivery"
    __table_args__ = (
        UniqueConstraint(
            "chat_id", "sender_id", "client_id", name="uq_delivery_request"
        ),
        Index("ix_delivery_chat_version", "chat_id", "version"),
    )

    version: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"))
    # Keep the ID even if account deletion physically removes the original.
    message_id: Mapped[int] = mapped_column(unique=True)
    sender_id: Mapped[int | None]
    client_id: Mapped[UUID | None]
