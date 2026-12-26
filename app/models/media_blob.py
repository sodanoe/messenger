"""Physical content for uploader-scoped deduplication.

A blob is never an authorization object or a public download route. Logical
MediaFile rows keep independent ownership, filename, ACL, quota and expiry.
"""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MediaBlob(Base):
    __tablename__ = "media_blobs"
    __table_args__ = (
        UniqueConstraint("owner_id", "raw_sha256", "profile", name="uq_media_blob_owner_digest_profile"),
        CheckConstraint("raw_size >= 0 AND size >= 0", name="ck_media_blob_nonnegative_sizes"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    raw_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    profile: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_size: Mapped[int] = mapped_column(Integer, nullable=False)
    output_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    path: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
