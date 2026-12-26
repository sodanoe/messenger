"""One bounded raster derivative per uploader-scoped video blob."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, LargeBinary, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class VideoPoster(Base):
    __tablename__ = "video_posters"
    __table_args__ = (
        CheckConstraint("octet_length(image) BETWEEN 1 AND 65536", name="ck_video_poster_bytes"),
    )

    blob_id: Mapped[int] = mapped_column(ForeignKey("media_blobs.id", ondelete="CASCADE"), primary_key=True)
    image: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
