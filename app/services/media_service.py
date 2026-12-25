import asyncio
import io
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageOps, ImageSequence
from pillow_heif import register_heif_opener
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.repositories.media_repo import MediaRepository
from app.services.attachment import FILE_EXTENSION, attachment_name, check_file_content
from app.services.file_cleanup import commit_upload, remove_files, reserve_upload

# Ограниченный пул для обработки изображений (2 потока максимум)
_IMAGE_EXECUTOR = ThreadPoolExecutor(max_workers=2)

# HEIC support
register_heif_opener()

logger = logging.getLogger(__name__)


class MediaService:
    ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif"}
    ALLOWED_MIMES = {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/heic",
        "image/heif",
    }

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = MediaRepository(db)
        self.media_dir = Path(settings.MEDIA_DIR)

    async def _get_setting(self, key: str, default: int) -> int:
        """Одиночный get (оставлен для обратной совместимости)."""
        try:
            from app.core.redis_client import get_redis

            val = await get_redis().get(f"admin:media:{key}")
            return int(val) if val else default
        except Exception as e:
            logger.warning(f"Redis unavailable for {key}: {e}")
            return default

    async def _get_settings_bulk(
        self,
        keys_defaults: dict[str, int],
    ) -> dict[str, int]:
        """Один mget вместо N последовательных get."""
        keys = list(keys_defaults.keys())
        try:
            from app.core.redis_client import get_redis

            values = await get_redis().mget(*[f"admin:media:{k}" for k in keys])
            return {
                k: (int(v) if v else keys_defaults[k]) for k, v in zip(keys, values)
            }
        except Exception as e:
            logger.warning(f"Redis unavailable for bulk settings: {e}")
            return dict(keys_defaults)

    @classmethod
    async def read_image(cls, file: UploadFile) -> tuple[bytes, str]:
        content = await file.read(settings.MEDIA_MAX_UPLOAD_MB * 1024 * 1024 + 1)

        if len(content) > settings.MEDIA_MAX_UPLOAD_MB * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail=f"File too large. Max {settings.MEDIA_MAX_UPLOAD_MB}MB",
            )

        mime_type = cls._guess_mime(content[:1024])

        if mime_type not in cls.ALLOWED_MIMES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Only images (JPEG, PNG, GIF, WebP, HEIC) are allowed",
            )

        return content, mime_type

    async def upload(self, user_id: int, file: UploadFile) -> dict:
        content, mime_type = await self.read_image(file)
        # Один mget вместо 3 последовательных get
        _s = await self._get_settings_bulk(
            {
                "max_size": settings.MEDIA_MAX_SIZE,
                "colors": settings.MEDIA_COLORS,
                "quality": settings.MEDIA_QUALITY,
            }
        )
        max_size = _s["max_size"]
        colors = _s["colors"]
        quality = _s["quality"]

        try:
            loop = asyncio.get_running_loop()
            processed_content, ext = await loop.run_in_executor(
                _IMAGE_EXECUTOR,
                self._process_image_sync,
                content,
                mime_type,
                max_size,
                colors,
                quality,
            )
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid image: {str(e)}",
            )

        return await self._store(user_id, processed_content, ext, (file.filename or "unknown")[:256])

    async def upload_file(self, user_id: int, file: UploadFile) -> dict:
        name = attachment_name(file.filename or "")
        limit = settings.MEDIA_MAX_UPLOAD_MB * 1024**2
        content = await file.read(limit + 1)
        if len(content) > limit:
            raise HTTPException(413, f"File too large. Max {settings.MEDIA_MAX_UPLOAD_MB}MB")
        if not await asyncio.to_thread(check_file_content, content, Path(name).suffix.lower()):
            raise HTTPException(415, "Attachment contents do not match a supported format")
        return await self._store(user_id, content, FILE_EXTENSION, name)

    async def _store(self, user_id: int, processed_content: bytes, ext: str, original_name: str) -> dict:
        # Storage quotas, locking, disk-space check and cleanup are shared.
        date_path = datetime.now().strftime("%Y/%m/%d")
        target_dir = self.media_dir / date_path
        target_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid.uuid4().hex}{ext}"
        file_path = target_dir / filename

        # В БД и API — с /media
        relative_path = f"/media/{date_path}/{filename}"

        await reserve_upload(self.db, target_dir, len(processed_content))
        size = len(processed_content)
        if (
            await self.repo.get_total_size() + size
            > settings.MEDIA_STORAGE_LIMIT_MB * 1024**2
        ):
            raise HTTPException(507, "Attachment storage full")
        if settings.MEDIA_USER_LIMIT_MB and (
            await self.repo.get_total_size(user_id) + size
            > settings.MEDIA_USER_LIMIT_MB * 1024**2
        ):
            raise HTTPException(413, "Attachment quota exceeded")

        media = await self.repo.create(
            uploader_id=user_id,
            path=relative_path,
            original_name=original_name,
            size=len(processed_content),
        )

        await commit_upload(self.db, file_path, processed_content)

        return {
            "id": media.id,
            "url": relative_path,
            "original_name": media.original_name,
            "size": media.size,
        }

    @staticmethod
    def _process_image_sync(
        content: bytes,
        mime_type: str,
        max_size: int,
        colors: int,
        quality: int,
    ) -> tuple[bytes, str]:
        img = Image.open(
            io.BytesIO(content), formats=("JPEG", "PNG", "WEBP", "GIF", "HEIF")
        )
        if img.width * img.height > 50_000_000:
            raise ValueError("Image too large")

        # 1. ОБРАБОТКА GIF (отдельная логика для сохранения анимации)
        if mime_type == "image/gif":
            frames = []
            # Сохраняем длительность кадров из оригинала
            duration = img.info.get("duration", 100)

            for frame in ImageSequence.Iterator(img):
                # Копируем кадр, так как Iterator меняет состояние объекта img
                if (
                    len(frames) >= 500
                    or (len(frames) + 1) * img.width * img.height > 50_000_000
                ):
                    raise ValueError("Animation too large")
                curr = frame.copy()

                # Ресайз кадра, если он превышает лимит
                if max_size and max(curr.size) > max_size:
                    ratio = max_size / max(curr.size)
                    new_size = (
                        max(1, int(curr.size[0] * ratio)),
                        max(1, int(curr.size[1] * ratio)),
                    )
                    curr = curr.resize(new_size, Image.Resampling.LANCZOS)

                frames.append(curr)

            if not frames:
                raise ValueError("Empty GIF")

            output = io.BytesIO()
            # Сохраняем как анимированный GIF
            frames[0].save(
                output,
                format="GIF",
                save_all=True,
                append_images=frames[1:],
                optimize=True,
                loop=0,  # Бесконечный цикл
                duration=duration,
            )
            return output.getvalue(), ".gif"

        # 2. ОБРАБОТКА СТАТИЧНЫХ ИЗОБРАЖЕНИЙ (JPEG, PNG, WEBP, HEIC)
        # Применяем поворот на основе EXIF (для iPhone) только здесь
        img = ImageOps.exif_transpose(img)

        # Нормализация цвета (удаление прозрачности для JPEG)
        if img.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")

            # Используем альфа-канал как маску, если он есть
            mask = img.split()[-1] if img.mode == "RGBA" else None
            background.paste(img, mask=mask)
            img = background
        elif img.mode != "RGB":
            img = img.convert("RGB")

        # Ресайз статики
        if max_size and max(img.size) > max_size:
            ratio = max_size / max(img.size)
            new_size = (
                max(1, int(img.size[0] * ratio)),
                max(1, int(img.size[1] * ratio)),
            )
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        output = io.BytesIO()
        img.save(
            output,
            format="JPEG",
            quality=quality,
            optimize=True,
            progressive=True,
            subsampling="4:2:0",
        )

        return output.getvalue(), ".jpg"

    @staticmethod
    def _guess_mime(header: bytes) -> str:
        if header.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if header.startswith(b"GIF87a") or header.startswith(b"GIF89a"):
            return "image/gif"
        if header.startswith(b"RIFF") and b"WEBP" in header[:12]:
            return "image/webp"
        if header[4:8] == b"ftyp" and header[8:12] in (
            b"heic",
            b"heif",
            b"heix",
            b"mif1",
        ):
            return "image/heic"
        return "application/octet-stream"

    async def cleanup_old_files(self) -> int:
        # Each worker starts a scheduler. Only one may run cleanup at a time.
        locked = await self.db.scalar(
            select(func.pg_try_advisory_xact_lock(0x4D534743))
        )
        if not locked:
            return 0
        paths = []
        ttl_days = settings.MEDIA_TTL_DAYS

        cutoff = datetime.now(timezone.utc) - timedelta(days=ttl_days)
        expired_files = await self.repo.delete_old_files(cutoff)

        for media in expired_files:
            paths.append(media.path)
            await self.repo.delete_media(media.id)

        await self.db.commit()
        await remove_files(paths)
        return len(paths)
