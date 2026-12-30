"""Private per-account sidebar categories, independent of chat authority."""
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ChatCategoryLayout(Base):
    __tablename__ = "chat_category_layouts"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[UUID] = mapped_column(Uuid, nullable=False)


class ChatCategory(Base):
    __tablename__ = "chat_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    name_key: Mapped[str] = mapped_column(String(160), nullable=False)
    position: Mapped[int] = mapped_column(nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "id", name="uq_chat_category_owner_id"),
        UniqueConstraint("user_id", "name_key", name="uq_chat_category_owner_name"),
        # Reordering swaps ranks under one account lock and transaction.
        UniqueConstraint("user_id", "position", name="uq_chat_category_owner_position",
                         deferrable=True, initially="DEFERRED"),
        CheckConstraint("position BETWEEN 0 AND 29", name="ck_chat_category_position"),
        CheckConstraint("length(name) BETWEEN 1 AND 40", name="ck_chat_category_name"),
    )
